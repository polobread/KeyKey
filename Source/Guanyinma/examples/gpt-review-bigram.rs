//! Reproduce the GPT Bigram model, or build with the replay engine's number/unit predicate.
#[path = "../src/number_unit.rs"]
#[allow(dead_code)]
mod number_unit;

use rusqlite::{params, Connection, OpenFlags};
use serde::Deserialize;
use std::collections::HashMap;
use std::error::Error;
use std::fs::{self, File};
use std::io::{BufRead, BufReader};
use std::path::{Path, PathBuf};

type Result<T> = std::result::Result<T, Box<dyn Error>>;

#[derive(Deserialize)]
struct Pair(String, String, u64, bool, bool, bool);

struct Reading {
    query: String,
    mass: f64,
}

fn read_vocab(db: &Connection) -> Result<HashMap<String, Vec<Reading>>> {
    let mut statement = db.prepare(
        "SELECT qstring, current, probability FROM unigrams
         WHERE current <> '' AND NOT (qstring = 'S3' AND current = '勒')
         ORDER BY qstring, current",
    )?;
    let rows = statement.query_map([], |row| {
        let probability: f64 = row.get(2)?;
        Ok((
            row.get::<_, String>(1)?,
            Reading {
                query: row.get(0)?,
                mass: 10.0_f64.powf(probability),
            },
        ))
    })?;
    let mut readings: HashMap<String, Vec<Reading>> = HashMap::new();
    for row in rows {
        let (word, reading) = row?;
        readings.entry(word).or_default().push(reading);
    }
    Ok(readings)
}

fn rebuild(
    model: &Path,
    pairs_file: &Path,
    output: &Path,
    aligned: bool,
    prior: f64,
    cap: u64,
) -> Result<()> {
    let staging = output.with_extension("tmp.db");
    if output.exists() || staging.exists() {
        return Err(format!("Already exists: {}", output.display()).into());
    }
    let base = Connection::open_with_flags(model, OpenFlags::SQLITE_OPEN_READ_ONLY)?;
    let readings = read_vocab(&base)?;
    drop(base);
    let masses: HashMap<&str, f64> = readings
        .iter()
        .map(|(word, roster)| {
            (
                word.as_str(),
                roster.iter().map(|reading| reading.mass).sum(),
            )
        })
        .collect();
    let mut included = Vec::new();
    let mut outgoing = HashMap::<String, u64>::new();
    let (mut sentence_ends, mut tokens, mut skipped_number) = (0, 0, 0);
    for line in BufReader::new(File::open(pairs_file)?).lines() {
        let Pair(left, right, count, geographic, old_number_unit, other_number) =
            serde_json::from_str(&line?)?;
        if right.is_empty() {
            if !left.is_empty() {
                sentence_ends += count;
            }
        } else {
            tokens += count;
        }
        let missing = [&left, &right]
            .iter()
            .any(|word| !word.is_empty() && !readings.contains_key(word.as_str()));
        if geographic || missing {
            continue;
        }
        let number_unit = if aligned {
            number_unit::joins(&left, &right)
        } else {
            old_number_unit
        };
        if number_unit || other_number {
            skipped_number += 1;
            continue;
        }
        let capped = count.min(cap);
        *outgoing.entry(left.clone()).or_default() += capped;
        included.push((left, right, capped));
    }

    let eos = sentence_ends as f64 / (tokens + sentence_ends) as f64;
    let start = [Reading {
        query: "!".into(),
        mass: 1.0,
    }];
    let end = [Reading {
        query: "$".into(),
        mass: eos,
    }];
    fs::copy(model, &staging)?;
    let mut db = Connection::open(&staging)?;
    let tx = db.transaction()?;
    tx.execute("DELETE FROM bigrams", [])?;
    let mut bigrams = 0;
    {
        let mut insert = tx.prepare("INSERT INTO bigrams VALUES (?1, ?2, ?3, ?4)")?;
        for (left, right, count) in &included {
            let left_readings = readings.get(left).map_or(start.as_slice(), Vec::as_slice);
            let right_readings = readings.get(right).map_or(end.as_slice(), Vec::as_slice);
            let denominator = outgoing[left] as f64 + prior;
            let count = *count as f64;
            let ratio = if right.is_empty() {
                0.0
            } else {
                count / masses[right.as_str()]
            };
            let final_count = if right.is_empty() { count } else { 0.0 };
            for target in right_readings {
                let probability = ((target.mass * ratio + prior * target.mass + final_count)
                    / denominator)
                    .log10();
                if !probability.is_finite() {
                    return Err(format!("Invalid probability for {left}/{right}").into());
                }
                for source in left_readings {
                    let query = format!("{} {}", source.query, target.query);
                    bigrams += insert.execute(params![query, left, right, probability])?;
                }
            }
        }
    }
    tx.execute(
        "UPDATE unigrams SET backoff=0 WHERE current<>'' OR qstring='!'",
        [],
    )?;
    {
        let mut update = tx.prepare(
            "UPDATE unigrams SET backoff=?1 WHERE current=?2 AND (current<>'' OR qstring='!')",
        )?;
        for (word, count) in &outgoing {
            let backoff = (prior / (prior + *count as f64)).log10();
            update.execute(params![backoff, word])?;
        }
    }
    tx.commit()?;
    db.execute_batch("VACUUM")?;
    let status: String = db.query_row("PRAGMA integrity_check", [], |row| row.get(0))?;
    if status != "ok" {
        return Err(status.into());
    }
    drop(db);
    fs::rename(staging, output)?;
    println!(
        "{}",
        serde_json::json!({
            "bigrams": bigrams, "text_pairs": included.len(), "suppressed_numeric_pairs": skipped_number,
            "eos_background": eos
        })
    );
    Ok(())
}

fn main() -> Result<()> {
    let args: Vec<_> = std::env::args().skip(1).collect();
    let [mode, model, pairs, output, prior, cap] = args.as_slice() else {
        return Err("usage: build-bigram legacy|aligned MODEL PAIRS OUTPUT PRIOR CAP".into());
    };
    let aligned = match mode.as_str() {
        "legacy" => false,
        "aligned" => true,
        _ => return Err("expected legacy or aligned".into()),
    };
    rebuild(
        &PathBuf::from(model),
        Path::new(pairs),
        Path::new(output),
        aligned,
        prior.parse()?,
        cap.parse()?,
    )
}
