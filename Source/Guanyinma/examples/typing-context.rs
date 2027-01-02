//! Isolated native context-model protocol. Original code, MIT.
use guanyinma::context_model::{ContextController, ContextModel};
use guanyinma::walker::SmartGraph;
use guanyinma::{LearningOptions, ModelDatabase, SmartCandidate, UserSnapshot};
use serde_json::{json, Value};
use std::io::{self, BufRead, Write};
use std::time::Instant;
fn state(g: &SmartGraph, popped: &str) -> Value {
    json!({"text":g.text(),"popped":popped,"segments":g.segments().iter().map(|s|
        json!({"start":s.start,"length":s.span,"text":s.text,
               "query":g.readings()[s.start..s.start+s.span].concat()})).collect::<Vec<_>>()})
}
fn main() -> Result<(), Box<dyn std::error::Error>> {
    let args: Vec<_> = std::env::args().skip(1).collect();
    let infer = args.first().is_some_and(|s| s == "--infer");
    let model_path = if infer {
        args.get(1)
    } else {
        args.iter()
            .position(|s| s == "--context-model")
            .and_then(|i| args.get(i + 1))
    };
    let model = model_path
        .map(|p| ContextModel::open(std::path::Path::new(p)))
        .transpose()?;
    let db = if infer {
        None
    } else {
        Some(ModelDatabase::open(
            args.first().ok_or("DATABASE required")?,
        )?)
    };
    let mut graph = SmartGraph::new();
    if let Some(db) = &db {
        graph.set_user_data(
            db,
            &UserSnapshot::default(),
            LearningOptions {
                user_phrases: false,
                candidate_overrides: false,
                bigrams: false,
                table_learning: false,
            },
        )?;
    }
    let mut controller = ContextController::default();
    let mut candidates: Vec<SmartCandidate> = Vec::new();
    let mut output = io::stdout().lock();
    for line in io::stdin().lock().lines() {
        let line = line?;
        let result = (|| -> Result<Value, Box<dyn std::error::Error>> {
            if infer {
                let request: Value = serde_json::from_str(&line)?;
                let contexts = request.as_array().ok_or("Inference requires JSON batch")?;
                let model = model.as_ref().ok_or("Model required")?;
                let mut result = Vec::new();
                for row in contexts {
                    let context: Vec<String> = serde_json::from_value(row["context"].clone())?;
                    let start = Instant::now();
                    let inference =
                        model.infer(row["group"].as_str().ok_or("group required")?, &context)?;
                    let mut v = serde_json::to_value(inference)?;
                    v["latency_ns"] = json!(start.elapsed().as_nanos() as u64);
                    result.push(v);
                }
                return Ok(json!(result));
            }
            let (cmd, arg) = line.split_once('\t').unwrap_or((&line, ""));
            match cmd {
                "model" => {
                    return Ok(model
                        .as_ref()
                        .map_or(json!({"enabled":false}), |m| m.identity()))
                }
                "reset" => {
                    graph.clear();
                    controller.reset();
                    candidates.clear();
                }
                "guard" => {
                    controller.barriers(serde_json::from_str(arg)?);
                }
                "insert" => {
                    if arg.len() != 2 || !graph.insert(db.as_ref().unwrap(), graph.len(), arg)? {
                        return Err("Invalid reading".into());
                    }
                    controller.refresh(&mut graph);
                    candidates.clear();
                }
                "context" => {
                    let events = if let Some(m) = &model {
                        controller.observe(&mut graph, m, arg)?
                    } else {
                        Vec::new()
                    };
                    candidates.clear();
                    let mut v = state(&graph, "");
                    v["events"] = json!(events);
                    return Ok(v);
                }
                "candidates" => {
                    candidates =
                        controller.ranked_candidates(graph.candidates_at(arg.parse()?, false));
                    return Ok(json!(candidates.iter().map(|c|json!({"start":c.start,"length":c.span,"text":c.text,"query":c.query})).collect::<Vec<_>>()));
                }
                "select" => {
                    let c = candidates
                        .get(arg.parse::<usize>()?)
                        .ok_or("Invalid rank")?
                        .clone();
                    controller.before_manual(&mut graph, &c);
                    if !graph.select(&c) {
                        return Err("Selection failed".into());
                    }
                    controller.refresh(&mut graph);
                    candidates.clear();
                }
                "shift" => {
                    let p = graph.shift().ok_or("No segment")?;
                    controller.shifted(&mut graph, p.span);
                    candidates.clear();
                    return Ok(state(&graph, &p.text));
                }
                _ => return Err("Unknown command".into()),
            }
            Ok(state(&graph, ""))
        })();
        let value = result.unwrap_or_else(|e| json!({"error":e.to_string()}));
        writeln!(output, "{value}")?;
        output.flush()?;
    }
    Ok(())
}
