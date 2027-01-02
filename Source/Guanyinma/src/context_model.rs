//! Native context-model inference. Compiled only with context-model-experiment.
//! Original code, MIT. A frontend must supply a validated model resource to opt in.
use crate::walker::{SmartCandidate, SmartGraph};
use serde::{Deserialize, Serialize};
use std::collections::{BTreeMap, HashMap, HashSet};
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex, OnceLock, Weak};
use std::time::SystemTime;

#[derive(Clone, Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct Tensor {
    shape: Vec<usize>,
    values: Vec<f32>,
}
#[derive(Clone, Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Group {
    pub id: String,
    pub characters: String,
    pub reading: String,
    pub query: String,
}
#[derive(Clone, Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct Network {
    embedding: usize,
    channels: usize,
    hidden: usize,
    dropout: f64,
}
#[derive(Clone, Copy, Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Threshold {
    pub confidence: f64,
    pub margin: f64,
}
#[derive(Clone, Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct Policy {
    settle: usize,
    buffer: usize,
}
#[derive(Clone, Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct Payload {
    format: String,
    source_checkpoint_sha256: String,
    dataset_sha256: String,
    radius: usize,
    vocabulary: Vec<String>,
    groups: Vec<Group>,
    network: Network,
    inference_bias: Vec<Vec<f32>>,
    temperatures: Vec<f32>,
    thresholds: BTreeMap<String, Threshold>,
    policy: Policy,
    weights: BTreeMap<String, Tensor>,
}
#[derive(Debug)]
pub struct ContextModel {
    data: Payload,
    vocabulary: HashMap<String, usize>,
}
#[derive(Clone, Debug, Serialize)]
pub struct Inference {
    pub logits: Vec<f32>,
    pub probabilities: Vec<f32>,
    pub prediction: String,
    pub proposal: Option<String>,
    pub confidence: f64,
    pub margin: f64,
}
fn valid_hash(value: &str) -> bool {
    value.len() == 64 && value.bytes().all(|b| b.is_ascii_hexdigit())
}
fn gelu(x: f32) -> f32 {
    // Abramowitz-Stegun erf approximation; probability/decision parity is
    // verified against PyTorch before any exported model is evaluated.
    let z = f64::from(x) / std::f64::consts::SQRT_2;
    let t = 1.0 / (1.0 + 0.3275911 * z.abs());
    let p = (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - 0.284496736) * t
        + 0.254829592)
        * t;
    let erf = z.signum() * (1.0 - p * (-z * z).exp());
    (0.5 * f64::from(x) * (1.0 + erf)) as f32
}
impl ContextModel {
    /// Share immutable weights while live sessions need them. A disabled session
    /// owns no model; Weak entries never keep weights resident on their own.
    pub fn shared(path: &Path) -> Result<Arc<Self>, String> {
        type CacheKey = (PathBuf, SystemTime, u64);
        static CACHE: OnceLock<Mutex<HashMap<CacheKey, Weak<ContextModel>>>> = OnceLock::new();
        let path = path.canonicalize().map_err(|e| e.to_string())?;
        let meta = std::fs::metadata(&path).map_err(|e| e.to_string())?;
        let key = (
            path.clone(),
            meta.modified().map_err(|e| e.to_string())?,
            meta.len(),
        );
        let mut cache = CACHE
            .get_or_init(Mutex::default)
            .lock()
            .map_err(|_| "Context model cache is unavailable")?;
        cache.retain(|_, model| model.strong_count() > 0);
        if let Some(model) = cache.get(&key).and_then(Weak::upgrade) {
            return Ok(model);
        }
        let model = Arc::new(Self::open(&path)?);
        cache.insert(key, Arc::downgrade(&model));
        Ok(model)
    }
    pub fn open(path: &Path) -> Result<Self, String> {
        let size = std::fs::metadata(path).map_err(|e| e.to_string())?.len();
        if size > 64 * 1024 * 1024 {
            return Err("Context model exceeds size limit".into());
        }
        let text = std::fs::read_to_string(path).map_err(|e| e.to_string())?;
        Self::from_json(&text)
    }
    pub fn from_json(text: &str) -> Result<Self, String> {
        let d: Payload = serde_json::from_str(text).map_err(|e| e.to_string())?;
        if !["chichi77-context-v1", "chichi77-context-v2"].contains(&d.format.as_str())
            || !valid_hash(&d.source_checkpoint_sha256)
            || !valid_hash(&d.dataset_sha256)
        {
            return Err("Unsupported context model identity".into());
        }
        let n = &d.network;
        if !(1..=4).contains(&d.radius)
            || !(1..=256).contains(&n.embedding)
            || !(1..=256).contains(&n.channels)
            || !(1..=512).contains(&n.hidden)
            || !n.dropout.is_finite()
            || !(0.0..1.0).contains(&n.dropout)
            || d.policy.buffer != 10
            || !(d.radius + 1..=10).contains(&d.policy.settle)
            || !(3..=100_000).contains(&d.vocabulary.len())
            || !(1..=32).contains(&d.groups.len())
        {
            return Err("Invalid context model dimensions/policy".into());
        }
        let width = 2 * d.radius + 1;
        if d.vocabulary[..3] != ["<B>", "<UNK>", "<MASK>"] {
            return Err("Invalid vocabulary specials".into());
        }
        let vocabulary: HashMap<_, _> = d
            .vocabulary
            .iter()
            .enumerate()
            .map(|(i, s)| (s.clone(), i))
            .collect();
        if vocabulary.len() != d.vocabulary.len()
            || d.vocabulary[3..].iter().any(|s| s.chars().count() != 1)
        {
            return Err("Invalid or duplicate vocabulary".into());
        }
        if d.inference_bias.len() != d.groups.len()
            || d.temperatures.len() != d.groups.len()
            || d.thresholds.len() != d.groups.len()
        {
            return Err("Calibration dimensions differ".into());
        }
        let mut ids = HashSet::new();
        let mut queries = HashSet::new();
        let mut characters = HashSet::new();
        let mut expected = BTreeMap::new();
        expected.insert(
            "embedding.weight".to_owned(),
            vec![d.vocabulary.len(), n.embedding],
        );
        for (i, k) in [3, 5].into_iter().enumerate() {
            expected.insert(
                format!("convolutions.{i}.weight"),
                vec![n.channels, n.embedding, k],
            );
            expected.insert(format!("convolutions.{i}.bias"), vec![n.channels]);
        }
        expected.insert(
            "shared.0.weight".into(),
            vec![n.hidden, width * n.embedding + 2 * n.channels],
        );
        expected.insert("shared.0.bias".into(), vec![n.hidden]);
        for (i, g) in d.groups.iter().enumerate() {
            let count = g.characters.chars().count();
            let local: HashSet<_> = g.characters.chars().collect();
            if !(2..=8).contains(&count)
                || g.id.is_empty()
                || !g
                    .id
                    .bytes()
                    .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'_' || b == b'-')
                || !ids.insert(&g.id)
                || g.query.len() != 2
                || !g.query.is_ascii()
                || g.reading.is_empty()
                || !queries.insert(&g.query)
                || local.len() != count
                || (d.format == "chichi77-context-v1"
                    && g.characters.chars().any(|c| !characters.insert(c)))
            {
                return Err("Invalid context groups".into());
            }
            let threshold = d.thresholds.get(&g.id).ok_or("Missing threshold")?;
            if !threshold.confidence.is_finite()
                || !(0.0..=1.01).contains(&threshold.confidence)
                || !threshold.margin.is_finite()
                || !(0.0..=1.0).contains(&threshold.margin)
                || !d.temperatures[i].is_finite()
                || d.temperatures[i] <= 0.0
                || d.inference_bias[i].len() != count
                || d.inference_bias[i].iter().any(|v| !v.is_finite())
            {
                return Err("Invalid context calibration".into());
            }
            expected.insert(format!("heads.{i}.weight"), vec![count, n.hidden]);
            expected.insert(format!("heads.{i}.bias"), vec![count]);
        }
        if expected.len() != d.weights.len() {
            return Err("Unexpected model tensors".into());
        }
        let mut total = 0_usize;
        for (name, shape) in expected {
            let t = d.weights.get(&name).ok_or("Missing tensor")?;
            let count = shape
                .iter()
                .try_fold(1_usize, |a, b| a.checked_mul(*b))
                .ok_or("Tensor overflow")?;
            total = total.checked_add(count).ok_or("Parameter overflow")?;
            if t.shape != shape
                || t.values.len() != count
                || t.values.iter().any(|v| !v.is_finite())
                || total > 2_000_000
            {
                return Err(format!("Invalid tensor {name}"));
            }
        }
        Ok(Self {
            data: d,
            vocabulary,
        })
    }
    pub fn groups(&self) -> &[Group] {
        &self.data.groups
    }
    pub fn radius(&self) -> usize {
        self.data.radius
    }
    pub fn identity(&self) -> serde_json::Value {
        serde_json::json!({"format":self.data.format,"source_checkpoint_sha256":self.data.source_checkpoint_sha256,
                         "dataset_sha256":self.data.dataset_sha256,"groups":self.data.groups.iter().map(|g|g.id.clone()).collect::<Vec<_>>()})
    }
    fn values(&self, name: &str) -> &[f32] {
        &self.data.weights[name].values
    }
    fn linear(&self, name: &str, input: &[f32], outputs: usize) -> Vec<f32> {
        let weights = self.values(&format!("{name}.weight"));
        let bias = self.values(&format!("{name}.bias"));
        (0..outputs)
            .map(|o| {
                let sum = input
                    .iter()
                    .enumerate()
                    .fold(f64::from(bias[o]), |sum, (i, x)| {
                        sum + f64::from(*x) * f64::from(weights[o * input.len() + i])
                    });
                sum as f32
            })
            .collect()
    }
    pub fn infer(&self, group_id: &str, context: &[String]) -> Result<Inference, String> {
        let gi = self
            .data
            .groups
            .iter()
            .position(|g| g.id == group_id)
            .ok_or("Unsupported context group")?;
        let d = &self.data;
        let n = &d.network;
        let width = 2 * d.radius + 1;
        if context.len() != width || context[d.radius] != "<MASK>" {
            return Err("Invalid masked context".into());
        }
        let table = self.values("embedding.weight");
        let mut input = Vec::with_capacity(width * n.embedding + 2 * n.channels);
        for word in context {
            let id = *self.vocabulary.get(word).unwrap_or(&1);
            input.extend_from_slice(&table[id * n.embedding..(id + 1) * n.embedding]);
        }
        for (branch, kernel) in [3, 5].into_iter().enumerate() {
            let weights = self.values(&format!("convolutions.{branch}.weight"));
            let bias = self.values(&format!("convolutions.{branch}.bias"));
            for (out, b) in bias.iter().enumerate() {
                let mut best = 0_f32;
                for at in 0..width {
                    let mut sum = f64::from(*b);
                    for channel in 0..n.embedding {
                        for k in 0..kernel {
                            let p = at as isize + k as isize - (kernel / 2) as isize;
                            if (0..width as isize).contains(&p) {
                                sum += f64::from(input[p as usize * n.embedding + channel])
                                    * f64::from(
                                        weights[(out * n.embedding + channel) * kernel + k],
                                    );
                            }
                        }
                    }
                    best = best.max(sum as f32);
                }
                input.push(best);
            }
        }
        let hidden: Vec<_> = self
            .linear("shared.0", &input, n.hidden)
            .into_iter()
            .map(gelu)
            .collect();
        let count = d.groups[gi].characters.chars().count();
        let mut logits = self.linear(&format!("heads.{gi}"), &hidden, count);
        for (i, x) in logits.iter_mut().enumerate() {
            *x = (*x - d.inference_bias[gi][i]) / d.temperatures[gi];
        }
        if logits.iter().any(|x| !x.is_finite()) {
            return Err("Non-finite context inference".into());
        }
        let max = logits.iter().copied().fold(f32::NEG_INFINITY, f32::max);
        let exp: Vec<f64> = logits.iter().map(|x| f64::from(*x - max).exp()).collect();
        let sum: f64 = exp.iter().sum();
        let probabilities: Vec<f32> = exp.iter().map(|x| (x / sum) as f32).collect();
        let mut order: Vec<usize> = (0..count).collect();
        order.sort_by(|a, b| {
            probabilities[*b]
                .total_cmp(&probabilities[*a])
                .then(a.cmp(b))
        });
        let confidence = f64::from(probabilities[order[0]]);
        let margin = confidence - f64::from(probabilities[order[1]]);
        let prediction = d.groups[gi]
            .characters
            .chars()
            .nth(order[0])
            .unwrap()
            .to_string();
        let t = d.thresholds[&d.groups[gi].id];
        let proposal =
            (confidence >= t.confidence && margin >= t.margin).then(|| prediction.clone());
        Ok(Inference {
            logits,
            probabilities,
            prediction,
            proposal,
            confidence,
            margin,
        })
    }
}
#[derive(Clone, Serialize)]
pub struct DecisionEvent {
    pub position: usize,
    pub group: String,
    pub before: String,
    pub prediction: String,
    pub applied: bool,
    pub reason: String,
    pub confidence: f64,
    pub margin: f64,
    pub context: Vec<String>,
    pub query: String,
}
#[derive(Clone, Debug, Default)]
pub struct ContextController {
    offset: usize,
    seen: HashSet<usize>,
    barriers: HashSet<usize>,
    preferences: Vec<SmartCandidate>,
}
impl ContextController {
    pub fn reset(&mut self) {
        *self = Self::default();
    }
    pub fn barriers(&mut self, values: Vec<usize>) {
        self.barriers = values.into_iter().collect();
    }
    pub fn refresh(&mut self, graph: &mut SmartGraph) {
        self.preferences
            .retain(|p| graph.context_candidate_valid(p));
        graph.context_apply(&self.preferences);
    }
    pub fn before_manual(&mut self, graph: &mut SmartGraph, candidate: &SmartCandidate) {
        self.preferences.retain(|p| {
            p.start + p.span <= candidate.start || candidate.start + candidate.span <= p.start
        });
        graph.context_apply(&self.preferences);
        for p in candidate.start..candidate.start + candidate.span {
            self.seen.insert(self.offset + p);
        }
    }
    pub fn shifted(&mut self, graph: &mut SmartGraph, popped: usize) {
        self.offset += popped;
        self.preferences.retain_mut(|p| {
            if p.start < popped {
                return false;
            }
            p.start -= popped;
            true
        });
        self.seen.retain(|p| *p >= self.offset);
        self.refresh(graph);
    }
    pub fn ranked_candidates(&self, mut candidates: Vec<SmartCandidate>) -> Vec<SmartCandidate> {
        // Re-rank only a retained model preference; no new candidate is created.
        candidates.sort_by_key(|c| !self.preferences.iter().any(|p| p == c));
        candidates
    }
    pub fn observe(
        &mut self,
        graph: &mut SmartGraph,
        model: &ContextModel,
        boundary: &str,
    ) -> Result<Vec<DecisionEvent>, String> {
        if !["aged", "shift", "commit"].contains(&boundary) {
            return Err("Invalid context observation boundary".into());
        }
        self.refresh(graph);
        // Literal blocks may occupy one reading but several Unicode scalars.
        // Never interpret their text offsets as phonetic graph coordinates.
        if graph
            .segments()
            .iter()
            .any(|s| s.text.chars().count() != s.span)
        {
            return Ok(Vec::new());
        }
        let mut events = Vec::new();
        for _ in 0..=graph.len() {
            let limit = match boundary {
                "aged" => graph.len().saturating_sub(model.data.policy.settle - 1),
                "shift" => graph.segments().first().map_or(0, |s| s.span),
                _ => graph.len(),
            };
            let mut visited = false;
            for at in 0..limit.min(graph.len()) {
                let absolute = self.offset + at;
                if !self.seen.insert(absolute) {
                    continue;
                }
                visited = true;
                if self.barriers.contains(&absolute) || graph.context_is_protected(at) {
                    continue;
                }
                let visible: Vec<char> = graph.text().chars().collect();
                let query = &graph.readings()[at];
                let Some(group) = model
                    .groups()
                    .iter()
                    .find(|g| g.query == *query && g.characters.contains(visible[at]))
                else {
                    continue;
                };
                let radius = model.radius();
                let mut context = vec!["<B>".to_owned(); 2 * radius + 1];
                for (i, slot) in context.iter_mut().enumerate() {
                    let p = at as isize + i as isize - radius as isize;
                    if (0..visible.len() as isize).contains(&p) {
                        let p = p as usize;
                        let lo = p.min(at);
                        let hi = p.max(at);
                        if !(lo..=hi).any(|x| {
                            self.barriers.contains(&(self.offset + x))
                                || graph.readings()[x].len() != 2
                        }) {
                            *slot = visible[p].to_string();
                        }
                    }
                }
                context[radius] = "<MASK>".into();
                let result = model.infer(&group.id, &context)?;
                let mut event = DecisionEvent {
                    position: absolute,
                    group: group.id.clone(),
                    before: visible[at].to_string(),
                    prediction: result.prediction.clone(),
                    applied: false,
                    reason: "threshold_or_identity".into(),
                    confidence: result.confidence,
                    margin: result.margin,
                    context,
                    query: query.clone(),
                };
                if let Some(proposal) = result.proposal {
                    let predicted = proposal.chars().next().unwrap();
                    if predicted != visible[at] {
                        let chosen = graph.candidates_at(at, false).into_iter().find(|c| {
                            let text: Vec<char> = c.text.chars().collect();
                            let end = c.start + c.span;
                            text.len() == c.span
                                && end <= visible.len()
                                && text.iter().enumerate().all(|(j, ch)| {
                                    *ch == if c.start + j == at {
                                        predicted
                                    } else {
                                        visible[c.start + j]
                                    }
                                })
                                && (c.start..end).all(|p| {
                                    !graph.context_is_protected(p)
                                        && !self.barriers.contains(&(self.offset + p))
                                })
                                && self.preferences.iter().all(|p| {
                                    let overlap = c.start < p.start + p.span && p.start < end;
                                    !overlap || (c.start <= p.start && end >= p.start + p.span)
                                })
                        });
                        if let Some(candidate) = chosen {
                            let previous = graph.clone();
                            let mut prefs = self.preferences.clone();
                            prefs.retain(|p| {
                                p.start + p.span <= candidate.start
                                    || candidate.start + candidate.span <= p.start
                            });
                            prefs.push(candidate);
                            let mut expected = visible.clone();
                            expected[at] = predicted;
                            graph.context_apply(&prefs);
                            if graph.text() == expected.iter().collect::<String>() {
                                self.preferences = prefs;
                                event.applied = true;
                                event.reason = "existing_same_reading_candidate".into();
                            } else {
                                *graph = previous;
                                event.reason = "nonlocal_change_rejected".into();
                            }
                        } else {
                            event.reason = "no_compatible_existing_candidate".into();
                        }
                    }
                }
                events.push(event);
            }
            if !visited || boundary != "shift" {
                break;
            }
        }
        Ok(events)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    fn tiny() -> serde_json::Value {
        let tensor = |shape: Vec<usize>, values: Vec<f32>| json!({"shape":shape,"values":values});
        json!({"format":"chichi77-context-v1","source_checkpoint_sha256":"a".repeat(64),"dataset_sha256":"b".repeat(64),
        "radius":1,"vocabulary":["<B>","<UNK>","<MASK>"],
        "groups":[{"id":"yi","characters":"以已","reading":"ㄧˇ","query":"ab"}],
        "network":{"embedding":1,"channels":1,"hidden":1,"dropout":0.0},
        "inference_bias":[[0.,0.]],"temperatures":[1.],"thresholds":{"yi":{"confidence":0.9,"margin":0.5}},
        "policy":{"settle":5,"buffer":10},"weights":{
        "embedding.weight":tensor(vec![3,1],vec![0.;3]),
        "convolutions.0.weight":tensor(vec![1,1,3],vec![0.;3]),"convolutions.0.bias":tensor(vec![1],vec![0.]),
        "convolutions.1.weight":tensor(vec![1,1,5],vec![0.;5]),"convolutions.1.bias":tensor(vec![1],vec![0.]),
        "shared.0.weight":tensor(vec![1,5],vec![0.;5]),"shared.0.bias":tensor(vec![1],vec![0.]),
        "heads.0.weight":tensor(vec![2,1],vec![0.;2]),"heads.0.bias":tensor(vec![2],vec![0.,4.])}})
    }
    #[test]
    fn portable_model_validates_and_calibrates_with_frozen_thresholds() {
        let v = tiny();
        let m = ContextModel::from_json(&v.to_string()).unwrap();
        let context = vec!["<B>".into(), "<MASK>".into(), "陌".into()];
        let p = m.infer("yi", &context).unwrap();
        assert_eq!(p.proposal, Some("已".into()));
        assert!((p.probabilities[1] - 0.9820138).abs() < 1e-6);
        assert!(m.infer("unknown", &context).is_err());
        assert!(m.infer("yi", &context[..2]).is_err());
        let mut v = tiny();
        v["thresholds"]["yi"]["confidence"] = json!(1.01);
        assert!(ContextModel::from_json(&v.to_string())
            .unwrap()
            .infer("yi", &context)
            .unwrap()
            .proposal
            .is_none());
        v["weights"]["heads.0.weight"]["shape"] = json!([9, 9]);
        assert!(ContextModel::from_json(&v.to_string()).is_err());
        let mut v = tiny();
        v["unexpected"] = json!(true);
        assert!(ContextModel::from_json(&v.to_string()).is_err());
        let mut v = tiny();
        v["groups"][0]["characters"] = json!("以以");
        assert!(ContextModel::from_json(&v.to_string()).is_err());
    }
    #[test]
    fn invalid_extreme_dimensions_return_errors_before_arithmetic() {
        for radius in [0, 5, usize::MAX] {
            let mut v = tiny();
            v["radius"] = json!(radius);
            assert!(ContextModel::from_json(&v.to_string()).is_err());
        }
        let mut v = tiny();
        v["network"]["embedding"] = json!(usize::MAX);
        assert!(ContextModel::from_json(&v.to_string()).is_err());
    }
    #[test]
    fn gelu_matches_reference_values() {
        for (x, expected) in [
            (-3., -0.004049694),
            (-1., -0.15865526),
            (0., 0.),
            (1., 0.8413447),
            (3., 2.9959502),
        ] {
            assert!((gelu(x) - expected).abs() < 1e-6);
        }
    }
    #[test]
    fn controller_applies_only_live_unprotected_candidates_and_keeps_manual_choice() {
        use crate::{LearningOptions, ModelDatabase, UserSnapshot};
        use rusqlite::Connection;
        let dir = std::env::temp_dir().join(format!("guanyinma-context-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let path = dir.join("model.db");
        let c = Connection::open(&path).unwrap();
        c.execute_batch(
            "CREATE TABLE unigrams(qstring,current,probability,backoff);
            CREATE TABLE bigrams(qstring,previous,current,probability);
            CREATE TABLE 'Mandarin-bpmf-cin'(key,value);
            CREATE TABLE 'Generic-cj-cin'(key,value);CREATE TABLE 'Generic-simplex-cin'(key,value);
            INSERT INTO unigrams VALUES ('*','',-99,0),('!','',0,0),('$','',0,0),
            ('ab','以',-1,0),('ab','已',-2,0),('cd','甲',-1,0);",
        )
        .unwrap();
        drop(c);
        let db = ModelDatabase::open(&path).unwrap();
        let mut graph = SmartGraph::new();
        graph
            .set_user_data(
                &db,
                &UserSnapshot::default(),
                LearningOptions {
                    user_phrases: false,
                    candidate_overrides: false,
                    bigrams: false,
                    table_learning: false,
                },
            )
            .unwrap();
        let model = ContextModel::from_json(&tiny().to_string()).unwrap();
        let mut ctl = ContextController::default();
        graph.insert(&db, 0, "ab").unwrap();
        graph.insert(&db, 1, "cd").unwrap();
        assert!(ctl.observe(&mut graph, &model, "aged").unwrap().is_empty());
        let events = ctl.observe(&mut graph, &model, "commit").unwrap();
        assert!(events[0].applied);
        assert_eq!(graph.text(), "已甲");
        assert!(ctl
            .observe(&mut graph, &model, "commit")
            .unwrap()
            .is_empty());
        graph.insert(&db, 2, "cd").unwrap();
        ctl.refresh(&mut graph);
        assert_eq!(graph.text(), "已甲甲");
        let choice = graph
            .candidates_at(0, false)
            .into_iter()
            .find(|c| c.text == "以")
            .unwrap();
        ctl.before_manual(&mut graph, &choice);
        assert!(graph.select(&choice));
        ctl.refresh(&mut graph);
        assert_eq!(graph.text(), "以甲甲");
        ctl.observe(&mut graph, &model, "commit").unwrap();
        assert_eq!(graph.text(), "以甲甲");
        let popped = graph.shift().unwrap();
        ctl.shifted(&mut graph, popped.span);
        assert_eq!(popped.text, "以");
        graph.clear();
        ctl.reset();
        graph.insert(&db, 0, "ab").unwrap();
        ctl.barriers(vec![0]);
        assert!(ctl
            .observe(&mut graph, &model, "commit")
            .unwrap()
            .is_empty());
        assert_eq!(graph.text(), "以");
        graph.clear();
        ctl.reset();
        graph.insert(&db, 0, "ab").unwrap();
        ctl.observe(&mut graph, &model, "commit").unwrap();
        assert_eq!(graph.shift().unwrap().text, "已");
        assert!(graph.drain_user_changes().is_empty());
        drop(db);
        std::fs::remove_dir_all(dir).unwrap();
    }
    #[test]
    fn v2_routes_shared_characters_by_actual_query_and_reads_v1() {
        let mut v = tiny();
        v["format"] = json!("chichi77-context-v2");
        v["groups"][0] = json!({"id":"de","characters":"的得","reading":"ㄉㄜ˙","query":"nq"});
        v["groups"]
            .as_array_mut()
            .unwrap()
            .push(json!({"id":"di","characters":"的地","reading":"ㄉㄧˋ","query":":_"}));
        v["inference_bias"] = json!([[0., 0.], [0., 0.]]);
        v["temperatures"] = json!([1., 1.]);
        v["thresholds"] =
            json!({"de":{"confidence":0.9,"margin":0.5},"di":{"confidence":0.9,"margin":0.5}});
        v["weights"]["heads.1.weight"] = v["weights"]["heads.0.weight"].clone();
        v["weights"]["heads.1.bias"] = json!({"shape":[2],"values":[4.,0.]});
        let m = ContextModel::from_json(&v.to_string()).unwrap();
        let context = vec!["<B>".into(), "<MASK>".into(), "<B>".into()];
        assert_eq!(m.infer("de", &context).unwrap().proposal, Some("得".into()));
        assert_eq!(m.infer("di", &context).unwrap().proposal, Some("的".into()));
        // Exercise actual query-based dispatch, not just a named output head.
        let dir = std::env::temp_dir().join(format!("guanyinma-pairs-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let path = dir.join("model.db");
        let c = rusqlite::Connection::open(&path).unwrap();
        c.execute_batch(
            "CREATE TABLE unigrams(qstring,current,probability,backoff);
            CREATE TABLE bigrams(qstring,previous,current,probability);
            CREATE TABLE 'Mandarin-bpmf-cin'(key,value);CREATE TABLE 'Generic-cj-cin'(key,value);
            CREATE TABLE 'Generic-simplex-cin'(key,value);
            INSERT INTO unigrams VALUES ('*','',-99,0),('!','',0,0),('$','',0,0),
            ('nq','的',-1,0),('nq','得',-2,0),(':_','地',-1,0),(':_','的',-2,0);",
        )
        .unwrap();
        drop(c);
        let db = crate::ModelDatabase::open(&path).unwrap();
        let mut graph = SmartGraph::new();
        let mut ctl = ContextController::default();
        graph.insert(&db, 0, "nq").unwrap();
        let events = ctl.observe(&mut graph, &m, "commit").unwrap();
        assert_eq!(events[0].group, "de");
        assert_eq!(graph.text(), "得");
        assert_eq!(graph.readings(), ["nq"]);
        graph.clear();
        ctl.reset();
        graph.insert(&db, 0, ":_").unwrap();
        let events = ctl.observe(&mut graph, &m, "commit").unwrap();
        assert_eq!(events[0].group, "di");
        assert_eq!(graph.text(), "的");
        assert_eq!(graph.readings(), [":_"]);
        drop(db);
        std::fs::remove_dir_all(dir).unwrap();
        v["format"] = json!("chichi77-context-v1");
        assert!(ContextModel::from_json(&v.to_string()).is_err());
        assert!(ContextModel::from_json(&tiny().to_string()).is_ok());
        v["format"] = json!("chichi77-context-v2");
        v["groups"][1]["query"] = json!("nq");
        assert!(ContextModel::from_json(&v.to_string()).is_err());
    }
    fn session_fixture() -> (std::path::PathBuf, std::path::PathBuf) {
        use rusqlite::Connection;
        let stamp = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        let root = std::env::temp_dir().join(format!(
            "guanyinma-context-session-{}-{stamp}",
            std::process::id()
        ));
        std::fs::create_dir_all(&root).unwrap();
        let db = root.join("fixture.db");
        let conn = Connection::open(&db).unwrap();
        conn.execute_batch(
            "CREATE TABLE unigrams(qstring,current,probability,backoff);
            CREATE TABLE bigrams(qstring,previous,current,probability);
            CREATE TABLE 'Mandarin-bpmf-cin'(key,value);
            CREATE TABLE 'Generic-cj-cin'(key,value);CREATE TABLE 'Generic-simplex-cin'(key,value);
            INSERT INTO unigrams VALUES ('*','',-99,0),('!','',0,0),('$','',0,0),
            ('UO','以',-1,0),('UO','已',-2,0);",
        )
        .unwrap();
        let model = root.join("model.json");
        let mut value = tiny();
        value["groups"][0]["query"] = json!("UO");
        std::fs::write(&model, value.to_string()).unwrap();
        (db, model)
    }
    fn session(db: &Path, model: Option<&Path>) -> crate::InputSession {
        crate::InputSession::open(
            db,
            crate::SessionConfig {
                method: crate::InputMethod::Smart,
                profile: crate::BehaviorProfile::Desktop,
                context_model: model.map(|p| p.to_string_lossy().into_owned()),
                learning: crate::LearningOptions {
                    user_phrases: false,
                    candidate_overrides: false,
                    bigrams: false,
                    table_learning: false,
                },
                ..crate::SessionConfig::default()
            },
        )
        .unwrap()
    }
    fn type_session(session: &mut crate::InputSession, text: &str) -> String {
        let mut output = String::new();
        for ch in text.chars() {
            let state = session.apply(crate::InputOperation::character(ch)).unwrap();
            assert!(!state.effects.beep);
            output.push_str(&state.effects.commit);
        }
        output
    }
    #[test]
    fn native_session_opt_in_applies_at_stability_shift_and_commit_without_learning() {
        let (db, model) = session_fixture();
        let mut off = session(&db, None);
        type_session(&mut off, "u3u3u3u3u3");
        assert_eq!(off.snapshot().composition, "以".repeat(5));
        assert_eq!(
            off.apply(crate::InputOperation::Finish)
                .unwrap()
                .effects
                .commit,
            "以".repeat(5)
        );
        let mut on = session(&db, Some(&model));
        type_session(&mut on, "u3u3u3u3");
        assert_eq!(on.snapshot().composition, "以".repeat(4));
        type_session(&mut on, "u3");
        assert_eq!(on.snapshot().composition, "已以以以以");
        let mut committed = type_session(&mut on, &"u3".repeat(7));
        committed.push_str(
            &on.apply(crate::InputOperation::Finish)
                .unwrap()
                .effects
                .commit,
        );
        assert_eq!(committed, "已".repeat(12));
        assert!(on.snapshot().composition.is_empty());
        assert_eq!(on.snapshot().user_data.overrides, 0);
        assert_eq!(on.snapshot().user_data.bigrams, 0);
        type_session(&mut on, "u3");
        assert_eq!(
            on.apply(crate::InputOperation::Finish)
                .unwrap()
                .effects
                .commit,
            "已"
        );
        std::fs::remove_dir_all(db.parent().unwrap()).unwrap();
    }
    #[test]
    fn native_session_manual_choice_edits_and_literal_offsets_are_safe() {
        let (db, model) = session_fixture();
        let mut on = session(&db, Some(&model));
        type_session(&mut on, "u3u3u3u3u3");
        let opened = on
            .apply(crate::InputOperation::OpenCandidates { index: 0 })
            .unwrap();
        let rank = opened.candidates.iter().position(|c| c == "以").unwrap();
        on.apply(crate::InputOperation::Select { index: rank })
            .unwrap();
        let final_state = on.apply(crate::InputOperation::Finish).unwrap();
        assert_eq!(final_state.effects.commit, "以已已已已");
        type_session(&mut on, "u3u3u3");
        on.apply(crate::InputOperation::SetCursor { index: 1 })
            .unwrap();
        on.apply(crate::InputOperation::key(crate::Key::Delete))
            .unwrap();
        type_session(&mut on, "u3");
        assert_eq!(
            on.apply(crate::InputOperation::Finish)
                .unwrap()
                .effects
                .commit,
            "已".repeat(3)
        );
        type_session(&mut on, "u3");
        on.apply(crate::InputOperation::DirectText { text: "AB".into() })
            .unwrap();
        type_session(&mut on, "u3u3u3u3u3");
        let value = on
            .apply(crate::InputOperation::Finish)
            .unwrap()
            .effects
            .commit;
        assert_eq!(value.chars().filter(|&c| c == '以' || c == '已').count(), 6);
        assert_eq!(value.matches("AB").count(), 1);
        std::fs::remove_dir_all(db.parent().unwrap()).unwrap();
    }
    #[test]
    fn live_sessions_share_weights_and_bad_replacements_are_rejected() {
        let (db, path) = session_fixture();
        let first = ContextModel::shared(&path).unwrap();
        let second = ContextModel::shared(&path).unwrap();
        assert!(std::sync::Arc::ptr_eq(&first, &second));
        let weak = std::sync::Arc::downgrade(&first);
        drop(first);
        drop(second);
        assert!(
            weak.upgrade().is_none(),
            "cache alone does not retain disabled models"
        );
        std::fs::write(&path, "bad replacement").unwrap();
        assert!(crate::InputSession::open(
            &db,
            crate::SessionConfig {
                method: crate::InputMethod::Smart,
                context_model: Some(path.to_string_lossy().into_owned()),
                ..crate::SessionConfig::default()
            }
        )
        .is_err());
        assert!(
            crate::InputSession::open(
                &db,
                crate::SessionConfig {
                    method: crate::InputMethod::Smart,
                    ..crate::SessionConfig::default()
                }
            )
            .is_ok(),
            "disabled model does not read the broken resource"
        );
        std::fs::remove_dir_all(db.parent().unwrap()).unwrap();
    }
}
