//! The checks in `docs/roadmap.md` that the core can prove by itself.
#![allow(clippy::arithmetic_side_effects)]

mod common;

use common::{App, find, has};
use serde_json::{Value, json};

/// A small repeatable random source, so every trial can be run again.
struct Dice(u64);

impl Dice {
    fn roll(&mut self, sides: u64) -> u64 {
        self.0 ^= self.0 << 13;
        self.0 ^= self.0 >> 7;
        self.0 ^= self.0 << 17;
        self.0 % sides
    }
}

/// An app that says yes to everything and a server that never stops proposing.
fn busy_step(app: &mut App, dice: &mut Dice, epoch: u64, count: &mut u64, open: &mut Vec<Value>) -> Vec<Value> {
    if let Some(ask) = open.pop() {
        let effects = match ask["effect"].as_str().unwrap() {
            "check_target" => {
                let label = ["Bar", "Send", "Bold", "Delete"][dice.roll(4) as usize];
                app.seen(ask["id"].as_str().unwrap(), label, json!({}))
            }
            "perform" => app.done(ask["id"].as_str().unwrap()),
            _ => app.answer(&ask, true),
        };
        return collect(open, effects);
    }
    *count += 1;
    let kind = [
        json!({}),
        json!({"kind":"key","keys":["cmd","return"]}),
        json!({"kind":"type","text":"hi\n"}),
        json!({"kind":"open_app","app":"Notes"}),
    ][dice.roll(4) as usize]
        .clone();
    let extra = common::merged(json!({"epoch":epoch,"from_partial":dice.roll(3) == 0}), &kind);
    let effects = app.act(&format!("n{count}"), extra);
    collect(open, effects)
}

fn collect(open: &mut Vec<Value>, effects: Vec<Value>) -> Vec<Value> {
    let asks = |e: &&Value| matches!(e["effect"].as_str(), Some("check_target" | "perform" | "approval_show"));
    open.extend(effects.iter().filter(asks).cloned());
    effects
}

#[test]
fn no_input_after_stop_in_1000_trials() {
    let mut inputs_before = 0;
    for trial in 1..=1_000u64 {
        let (mut app, mut dice, mut count, mut open) = (App::working(), Dice(trial * 7_919), 0, Vec::new());
        for _ in 0..dice.roll(40) {
            let effects = busy_step(&mut app, &mut dice, 1, &mut count, &mut open);
            inputs_before += usize::from(has(&effects, "perform"));
        }
        let effects = if dice.roll(2) == 0 {
            app.event("stop")
        } else {
            app.event("escape");
            app.event("escape")
        };
        assert_eq!(effects[0]["effect"], "release_all", "trial {trial}");
        for step in 0..60 {
            // Late answers, old and new epochs, new tasks, time passing and a yes to an old question.
            let epoch = 1 + dice.roll(3);
            app.task(epoch, 1 + dice.roll(3), "working");
            let effects = match dice.roll(3) {
                0 => app.at(app.now + dice.roll(100_000), json!({"event":"tick"})),
                _ => busy_step(&mut app, &mut dice, epoch, &mut count, &mut open),
            };
            for banned in ["perform", "check_target", "approval_show"] {
                assert!(!has(&effects, banned), "trial {trial}, step {step}: {effects:?}");
            }
        }
    }
    assert!(inputs_before > 1_000, "the trials did too little before Stop: {inputs_before}");
}

#[test]
fn nothing_consequential_is_repeated_across_200_forced_disconnects() {
    let (mut performed, mut asked_again) = (0, 0);
    for cut in 0..200u64 {
        // The connection drops at a different moment each time: while checking, asking, approved, or under way.
        let (mut app, mut dice) = (App::working(), Dice(cut + 1));
        app.send(json!({"event":"frame","frame":1,"display":1}));
        let (mut sends, mut old_question) = (0, None);
        let mut last = app.act("send", json!({}));
        for moment in 0..4 {
            if moment == cut % 4 {
                break;
            }
            last = if has(&last, "check_target") {
                app.seen("send", "Send", json!({"app":"Mail"}))
            } else if let Some(shown) = find(&last, "approval_show").cloned() {
                old_question = Some(shown.clone());
                app.answer(&shown, true)
            } else {
                last
            };
            sends += usize::from(has(&last, "perform"));
        }
        app.send(json!({"event":"connection","up":false}));
        if dice.roll(2) == 0 {
            app.send(json!({"event":"performed","id":"send","ok":dice.roll(2) == 0}));
        }
        let back = app.at(app.now + dice.roll(90_000), json!({"event":"connection","up":true}));
        if !has(&back, "capture") {
            // Gone for so long that the request closed, so the person asks for the same thing again.
            asked_again += 1;
            app.typed("please");
            app.task(1, 1, "working");
        }
        // The server lost its place: it repeats the old step, then proposes the same thing again under new names.
        for (n, (id, frame)) in [("send", 1), ("send2", 1), ("send", 2), ("send3", 2)].into_iter().enumerate() {
            if n == 2 {
                app.send(json!({"event":"frame","frame":2,"display":1}));
            }
            let first = app.act(id, json!({"frame":frame}));
            let second = app.seen(id, "Send", json!({"app":"Mail"}));
            // An old name, or a step planned before the new picture, is not even asked about.
            let asks = has(&first, "check_target") || has(&second, "approval_show");
            assert_eq!(asks, id == "send3", "cut {cut}: {id} from picture {frame}");
            if let Some(shown) = &old_question {
                assert!(!has(&app.answer(shown, true), "check_target"), "cut {cut}: an old yes still counted");
            }
            app.at(app.now + 40_000, json!({"event":"tick"}));
            for effects in [&first, &second] {
                assert!(!has(effects, "perform"), "cut {cut}: repeated without a new yes: {effects:?}");
            }
        }
        performed += sends;
    }
    assert!(asked_again >= 20, "too few requests were closed by a long loss: {asked_again}");
    assert!(performed >= 40, "too few sends were under way when the connection dropped: {performed}");
}
