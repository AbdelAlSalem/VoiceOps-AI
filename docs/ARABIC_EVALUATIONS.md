# Arabic and English evaluations

Twelve fictional fixtures cover Modern Standard Arabic, Jordanian, Saudi, Egyptian, English, and mixed Arabic-English wording. They include appointment intent, names, days, times, periods, departments and approval expectations. The Arabic phrases use the same ClArTTS synthesizer. The mixed fixture joins separately generated Arabic and English segments. Human accent, room and microphone evaluation remains outstanding. [Fixture catalog](../benchmarks/voice_cases.json)

~~~powershell
$dir = Join-Path $env:TEMP 'voiceops-accuracy'
.\.venv-v2\Scripts\python.exe -X utf8 -m scripts.benchmark_stt --model small --beam 2 --fixtures (Join-Path $dir 'fixtures.json') --output (Join-Path $dir 'small.json')
.\.venv-v2\Scripts\python.exe -X utf8 -m scripts.benchmark_stt --model small --beam 1 --fixtures (Join-Path $dir 'fixtures.json') --output (Join-Path $dir 'small-beam1.json')
.\.venv-v2\Scripts\python.exe -X utf8 -m scripts.benchmark_stt --model base --beam 2 --fixtures (Join-Path $dir 'fixtures.json') --output (Join-Path $dir 'base.json')
.\.venv-v2\Scripts\python.exe -X utf8 -m scripts.benchmark_smart_turn --fixtures (Join-Path $dir 'fixtures.json') --model models\smart-turn\smart-turn-v3.2-cpu.onnx --output (Join-Path $dir 'smart-turn.json')
~~~

Reuse identical fixture bytes across candidates. Reports include the fixture SHA-256, WER, CER, entity recall, processing time, real-time factor, process CPU time and resident memory. Normalization folds Arabic alef variants, digits and diacritics, so a separate entity check is used for dates and numbers. The live model suite checks grounded answers and transactional approval. [Benchmarks](BENCHMARK_RESULTS.md) · [Evaluations](EVALUATIONS.md)

Small beam 2 produced 33.33% MSA WER, 50.00% Jordanian WER, 42.86% Saudi WER, 53.85% Egyptian WER, and 50.00% mixed-language WER. The mixed group has one file and the other Arabic groups have two each. These scores give examples of where names and details were lost in the synthetic benchmark.
