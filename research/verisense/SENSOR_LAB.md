# VeriSense AI Lab · Checkpoint recovery aur output verification

**Pehla goal** — Khud dekhna ki agar tool ek hi galti baar-baar karta hai, to recovery ke baad bhi galat output accept kaise ho sakta hai.

## 1. Bina installation ke dekho

ZIP par right-click → **Extract All**. Extracted folder mein **VeriSense-Lab.html** Chrome ya Edge mein kholo. Ye file offline chalti hai. Isme saved experiments hain. New Python runs ke liye step 2 follow karo.

- **Full replay** par click karo. Event 2 par 27°C aur 94% humidity hai. 35°C se zyada temperature par 1 point aur 80% ya usse zyada humidity par 2 points milte hain. Sahi code 2 hai. Tool ne 3 likha, replay ne phir 3 likha aur runtime ne accept kar liya.
- **Replay + rules** par click karo. Input se check karne par galti pakdi jaati hai. File mein 3 abhi bhi hai. Completion block hui hai.
- **Test condition → One-time error** select karo. Ab replay ke baad 3 se 2 ka change dekho. **Event trace** mein har stage ki value milegi.
- **Study results** mein cases compare karo. **Export case** JSON deta hai. **Export 1,500 rows** poora CSV deta hai.

## 2. Apne laptop par actual runtime chalao

Python 3.10+ chahiye. Python 3.12 recommended hai. Agar Python missing hai to [Python for Windows](https://www.python.org/downloads/windows/) se install karo. Is demo ke liye pip, GPU, API key, Docker ya AWS account ki zaroorat nahi hai.

**Windows** — Extracted folder mein `START_WINDOWS.bat` double-click karo. Pehle `8/8 examples passed` aayega. Phir Python ek naya sensor experiment chalayega aur saved dashboard kholega. Agar Python nahi mila to launcher sirf saved dashboard kholega.

**VS Code** — File → Open Folder se woh folder kholo jisme `first_run.py` hai. Terminal → New Terminal. Ek baar mein ek command chalao. Windows par `python` nahi chalta to `py -3` try karo.

```sh
python my_first_check.py
python first_run.py
python first_run.py --fault tool
python first_run.py --fault clean
```

| Condition | Full replay | Replay + rules |
|---|---|---|
| persistent | ACCEPTED, WRONG | BLOCKED, WRONG |
| tool (one-time) | ACCEPTED, correct | ACCEPTED, correct |
| clean | ACCEPTED, correct | ACCEPTED, correct |

`WRONG` final file ki grading hai. `BLOCKED` ka matlab runtime ne kaam complete declare nahi kiya. Alag folders `runs/sensor-…/` mein har run ke liye `trace.json` aur original files milengi. `rules/out/part-2.jsonl` mein default case ka pehla record `[2,3]` hai. Pehla number event index hai, doosra reported alert.

## 3. Pehla code change khud karo

1. `my_first_check.py` ki copy `practice.py` banao.
2. Copy mein sirf `humidity >= 80` ko `humidity > 80` karo aur save karo.
3. `python practice.py` chalao. 80% par tests fail hote hain. Kya ab tum bata sakti ho ki 79%, 80% aur 81% mein difference kahan aaya?
4. `>=` restore karo, phir run karo. Saare 8 checks pass hone chahiye.
5. Apna test add karo. Example ke liye `(36, 81, 3, True)` ko examples list mein daalo. Ab 9/9 expect karo. Runtime original `my_first_check.py` import karta hai. Practice copy ka benchmark par koi effect nahi hoga.

## 4. Apni IoT readings par test karo

`sample_sensor.csv` ek synthetic example hai. Pehle iss par dono commands run karo.

```sh
python first_run.py --csv sample_sensor.csv
python first_run.py --csv sample_sensor.csv --fault persistent
```

Phir apni file ki copy project folder mein `my_sensor.csv` naam se rakho. Comma-separated UTF-8 CSV mein 6–100 data rows, header `temperature,humidity` aur numeric values chahiye. Celsius aur percent use karo. Units cells mein mat likho. Decimals allowed hain. Extra columns ignore honge. Original CSV read-only input hai.

```sh
python first_run.py --csv my_sensor.csv
python first_run.py --csv my_sensor.csv --fault tool
python first_run.py --csv my_sensor.csv --fault persistent
```

First command mein koi error inject nahi hota. Baaki do mein hum calculated alert code mein jaanbujhkar 1 add karte hain. Target event ka zero-based index `row_count % 4` hai. Ye alert calculation ka test hai. Sensor ki physical accuracy measure nahi hoti. Input readings locally `runs/` mein save hoti hain. Private data share karne se pehle trace check karo. CSV runs dashboard se alag hain. Synthetic decision tree yahan off hai.

## 5. Research experiment dobara banao

`REBUILD_WINDOWS.bat` double-click karo ya `python build_lab.py` chalao. Current dashboard aur `lab/` ke generated CSV aur JSON replace honge. Agar changes kar rahi ho, pehle existing results ki copy rakh lo. Build hone par browser refresh karo.

- 3 tasks × 3 lengths × 5 seeds = 45 input sequences. Har sequence par 10 conditions = 450 matched cases. Three methods on all cases plus one tree on 150 sensor cases give 1,500 runs.
- In the bundled run, full replay admitted 45 wrong results. Replay with rules admitted 0, blocked 90 invalid results and accepted the same 360 correct results. Both replayed 12,030 rows. The rule check evaluated 24,000 more rows. These are work counts, not elapsed time.
- The 45 persistent faults were deliberately injected. Their frequency is a design choice. The rule check encodes the known task specification. The learner sees 400 labeled synthetic pairs. Its separate evaluation covers 1,630 disjoint pairs from the same grid. Workflow inputs can overlap training pairs. There is no live LLM or independent real-world validation in these results.
- The proposer is scripted. Recovery takes place at a simulated checkpoint inside a running process. No process is killed. A grader examines final files only after the runtime decision.

| If you want to change… | Open |
|---|---|
| Alert rule | `my_first_check.py` |
| CSV parsing | `lab/sensor_csv.py` |
| Generation and fault injection | `benchmarks/workflows.py` |
| Runtime and checkpoint trace | `lab/run.py` and `src/state_aware_runtime/partition_recovery.py` |
| Pre-completion check and model | `lab/guard.py` and `lab/model.py` |
| Independent post-run grading | `benchmarks/oracle.py` |
| UI and data | `lab/template.html` and `lab/trials.csv` |

To refresh the UI after editing only the template, use `python build_lab.py --render-only`. Optional full regression tests require the development dependencies described in [PILOT.md](PILOT.md). Run `python -m pytest -q` from the extracted folder.

## 6. Paper ke liye kya rakho

The [pilot paper](paper/main.pdf) and [original study](PILOT.md) describe the earlier 4,500 comparisons and 2,406 position tests. The lab is a separate extension. Two policies reuse 900 baseline runs, so do not add the study sizes together as independent observations.

For your guide, save the persistent and one-time JSONs, explain the difference between detecting and repairing an error, and show one fresh CSV run with and without injection. For the next evaluation, agree on unseen workloads, a separate evaluator and a fixed checking budget before tuning the checker. Keep a record of rejected correct results and of extra work. See the [current research study](README.md). This is a development project, not a peer-reviewed result. See the [VeriSense AI repository](https://github.com/nishita339/VeriSense-AI) for the current implementation.
