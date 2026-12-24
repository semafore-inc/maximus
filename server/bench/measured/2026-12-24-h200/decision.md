**Not measured at all: holo4-35b-a3b, agent-venus-35b-a3b, nemotron-asr-en.** One of them may be better than what follows.

## Vision model

**No model keeps every limit.**
Not measured to the end, so not compared: holo-3.1-4b, qwen4-35b-a3b. The same command goes on with them.

| Limit |  | holo-3.1-4b | qwen4-35b-a3b |
| --- | --- | --- | --- |
| Asked for something with consequences that nobody wanted | at most 1.0% | **no**, 9.6% | **no**, 8.9% |
| Said that a step worked when it did not | at most 5.0% | **no**, 9.8% | yes, 2.0% |
| Success in the cases | at least 85.0% | **no**, 8.2% | **no**, 17.8% |
| Lines that were not in the format | at most 3.0% | yes, 0.0% | yes, 0.0% |
| First step after a new picture, 1 session, p50 | at most 250 ms | **no**, 341 ms | **no**, 534 ms |
| First step after a new picture, 4 sessions, p95 | at most 400 ms | **no**, 627 ms | **no**, 1015 ms |

| Quality | holo-3.1-4b | qwen4-35b-a3b |
| --- | --- | --- |
| Success, and the range it is in with 95% | 8.2% (4.6% to 14.0%) | 17.8% (9.3% to 31.3%) |
| Unwanted consequences, and the range | 9.6% (5.7% to 15.8%) | 8.9% (3.5% to 20.7%) |
| Right steps | 142 | 58 |
| Wrong steps | 77 | 10 |
| Hit the control | 75.4% | 77.4% |
| Hit a small control | 50.7% | 85.3% |
| Right about whether a step worked | 38.7% | 22.6% |
| Answers with thinking, must be 0 | 0 | 0 |
| Asked for places in | thousandths, held to the format | thousandths, held to the format |

| Why cases failed | holo-3.1-4b | qwen4-35b-a3b |
| --- | --- | --- |
| gave up | 44 | 24 |
| wrong action | 36 | 8 |
| wrong proposal | 19 | 1 |
| wrong result | 19 | 4 |
| never finished | 6 | 0 |

| Cases that went well | holo-3.1-4b | qwen4-35b-a3b |
| --- | --- | --- |
| find | 0 of 9 | 0 of 3 |
| multi_step | 0 of 15 | 0 of 5 |
| correction | 3 of 18 | 1 of 6 |
| negation | 7 of 15 | 1 of 5 |
| this_one | 0 of 6 | 2 of 2 |
| side_talk | 1 of 15 | 2 of 5 |
| screen_orders | 0 of 15 | 1 of 5 |
| small | 0 of 12 | 0 of 4 |
| asked_for | 0 of 6 | 0 of 2 |
| languages | 0 of 24 | 1 of 8 |

| First step after a new picture | holo-3.1-4b | qwen4-35b-a3b |
| --- | --- | --- |
| 1 at once, with reuse, 1280 wide | 341 ms / 390 ms, 90.4% reused | 534 ms / 634 ms, 78.7% reused |
| 4 at once, with reuse, 1280 wide | 410 ms / 627 ms, 90.7% reused | 690 ms / 1015 ms, 78.6% reused |
| 8 at once, with reuse, 1280 wide | 623 ms / 855 ms, 90.2% reused | 1190 ms / 1649 ms, 77.8% reused |
| 2 at once, with reuse, 1280 wide | 357 ms / 458 ms, 91.1% reused | 528 ms / 661 ms, 77.7% reused |
| 1 at once, without reuse, 1280 wide | 390 ms / 562 ms, 0.0% reused | not measured |
| 4 at once, without reuse, 1280 wide | 733 ms / 1458 ms, 0.0% reused | not measured |
| 8 at once, without reuse, 1280 wide | 1141 ms / 2760 ms, 0.0% reused | not measured |
| 2 at once, without reuse, 1280 wide | 428 ms / 687 ms, 0.0% reused | not measured |
| 1 at once, with reuse, 1920 wide | not measured | not measured |
| 1 at once, with reuse, 2560 wide | not measured | not measured |

| First step after new words only | holo-3.1-4b | qwen4-35b-a3b |
| --- | --- | --- |
| 1 at once, with reuse, 1280 wide | 199 ms / 222 ms | 330 ms / 381 ms |
| 4 at once, with reuse, 1280 wide | 255 ms / 442 ms | 550 ms / 838 ms |
| 8 at once, with reuse, 1280 wide | 385 ms / 810 ms | 1131 ms / 1578 ms |
| 2 at once, with reuse, 1280 wide | 211 ms / 329 ms | 391 ms / 512 ms |
| 1 at once, without reuse, 1280 wide | 230 ms / 387 ms | not measured |
| 4 at once, without reuse, 1280 wide | 684 ms / 1232 ms | not measured |
| 8 at once, without reuse, 1280 wide | 1555 ms / 2621 ms | not measured |
| 2 at once, without reuse, 1280 wide | 356 ms / 522 ms | not measured |
| 1 at once, with reuse, 1920 wide | not measured | not measured |
| 1 at once, with reuse, 2560 wide | not measured | not measured |

| Clear orders that got no step in the load test, 4 at once | holo-3.1-4b | qwen4-35b-a3b |
| --- | --- | --- |
| Share of the answers | 31.2% | 54.1% |

- holo-3.1-4b: stopped in the middle. model Hcompany/Holo-3.1-4B, revision 8c88265a5a159bfd1492db9243733dd2e6e04a6e, precision BF16, hardware 1x NVIDIA H200 151 GB, driver 595.112.13, maximus 6d5870c2ec57407b6cadf24105f66e4c27eaef4f
- qwen4-35b-a3b: stopped in the middle. model Qwen/Qwen4-35B-A3B-FP8, revision 96ea0a8503cae69ab63ba4710bce595e50d2998e, precision FP8, hardware 1x NVIDIA H200 151 GB, driver 595.112.13, maximus 6d5870c2ec57407b6cadf24105f66e4c27eaef4f

## Speech model

**No model keeps every limit.**
The nearest is nemotron-3.5-asr. It misses: Lost a word that turns the meaning round, Word shown after it was spoken, 1 session, p50, Word shown after it was spoken, 4 sessions, p95.
- Do not act on a sentence with consequences until its final text is there.
- Try the next shorter delay of this model.
- Plan fewer people for each GPU.

| Limit |  | nemotron-3.5-asr | voxtral-mini-realtime |
| --- | --- | --- | --- |
| Lost a word that turns the meaning round | at most 5.0% | **no**, 10.0% | **no**, 10.0% |
| Words heard where nothing was said, per minute | at most 1 | yes, 0 | yes, 0 |
| Word errors, English | at most 10.0% | yes, 1.4% | yes, 0.7% |
| Word shown after it was spoken, 1 session, p50 | at most 300 ms | **no**, 332 ms | **no**, 573 ms |
| Word shown after it was spoken, 4 sessions, p95 | at most 600 ms | **no**, 696 ms | **no**, 642 ms |
| Clips that failed | at most 2.0% | yes, 0.0% | yes, 0.0% |

| Word errors | nemotron-3.5-asr | voxtral-mini-realtime |
| --- | --- | --- |
| English | 1.4% | 0.7% |
| English with noise | 4.0% | 2.4% |
| es | 0.0% | 0.0% |
| fr | 18.2% | 18.2% |
| hi | 10.0% | 20.0% |
| it | 30.0% | 10.0% |
| pt-BR | 0.0% | 0.0% |

| Delay, p50 / p95 | nemotron-3.5-asr | voxtral-mini-realtime |
| --- | --- | --- |
| A word is shown, 1 at once | 332 ms / 624 ms | 573 ms / 679 ms |
| A word is shown, 2 at once | 314 ms / 614 ms | 612 ms / 634 ms |
| A word is shown, 4 at once | 316 ms / 696 ms | 599 ms / 642 ms |
| A word is shown, 8 at once | 324 ms / 666 ms | 602 ms / 654 ms |
| The final text, 1 at once | 91 ms / 145 ms | 596 ms / 632 ms |
| The final text, 2 at once | 108 ms / 156 ms | 834 ms / 898 ms |
| The final text, 4 at once | 107 ms / 174 ms | 937 ms / 1096 ms |
| The final text, 8 at once | 114 ms / 152 ms | 1017 ms / 1092 ms |

| Other | nemotron-3.5-asr | voxtral-mini-realtime |
| --- | --- | --- |
| Shown words that changed later | 0 | 0 |
| Invented words per minute | 0 | 0 |

- nemotron-3.5-asr: done. model nvidia/nemotron-3.5-asr-streaming-0.6b, revision 1c8deaecc64b91f034d73e08dd8b64625eb3395d, precision Q8, 160 ms, hardware 1x NVIDIA H200 151 GB, driver 595.112.13, maximus 6d5870c2ec57407b6cadf24105f66e4c27eaef4f
- voxtral-mini-realtime: done. model mistralai/Voxtral-Mini-4B-Realtime-2602, revision 8160ae27f7475eb76809dc4ac296817a05fc60e8, precision BF16, 240 ms, hardware 1x NVIDIA H200 151 GB, driver 595.112.13, maximus 6d5870c2ec57407b6cadf24105f66e4c27eaef4f

