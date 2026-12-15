# Choosing a planner

Start with **Local commands**. It needs no weights. For unfamiliar control names, try **Local guide**. If you are building a new adapter, compare the same task with and without image input. [The observations sent to planners](../aftertouch/adapters/format.py) include untrusted screen content. Install only adapters and model servers you trust.

| Profile in [configs](../configs) | What leaves the runtime | What can come back |
| --- | --- | --- |
| `offline.toml` | Nothing, in-process English commands | One typed proposal |
| `simulation.toml` | Nothing, deterministic test double | The same language, with delay and optional faults |
| `llama-guide.toml` | An indirect teaching question and up to twelve visible slider names to a private Unix socket | One exact name to mark or a clarification. Named commands and all edits stay on the rule path |
| `llama-sliders.toml` | Current instruction, slider names, relevant prior names to the same socket | One constrained slider action. The host checks literal amounts and intent |
| `llama.toml` / `ollama.toml` | A scoped JPEG, visible controls, instruction and brief task context to a local server | A schema-constrained proposal with optional local image coordinates |
| `llama-labels.toml` / `ollama-labels.toml` | Same general task without pixels or coordinates | Name-based proposals |
| `chat-private.toml` | Labels and instructions over a private Unix socket, images opt-in | One proposal via Chat Completions |
| `compatible.toml` | Labels and instructions to a server you specify, images opt-in. Requires consent even on loopback | One proposal via Chat Completions |
| `openrouter.toml` / `anthropic.toml` | Labels and instructions to the named provider over HTTPS, images opt-in. Check downstream routing | One JSON proposal or one Messages tool call |
| `responses.toml` | Selected images, instructions and control details to OpenAI over HTTPS | A complete strict function call |
| `gemini.toml` | Selected JPEGs at most once a second and instructions to Google over TLS. The SDK can also explicitly stream synthetic test audio | One correlated native function call per turn, with cancellation |
| `dexter.toml` | Selected pixels and a mouse subgoal to a local specialist process | Time-indexed pointer proposals, subject to separate limits |

**Start with the smallest scope.** On the Mac, `offline`, `llama-guide`, `llama-labels`, `ollama-labels` and `chat-private` with images off can use the built-in picture or local front-window teaching. A local server can still relay data. Verify its configuration. Full window sessions can capture pictures for verification even when the planner receives labels alone.

A proposal still needs a current scope, grant, target, intent and gate at dispatch. A switch invalidates old work and approvals. The new destination has to be authorized independently. Switching to another profile cannot remove a local-only ceiling. The native bar creates a new session for changes of provider. Its microphone uses on-device speech, including when a remote planner is chosen.

## Bring your own model

For shell examples, activate the installed environment from the checkout with `source .venv/bin/activate` on Linux or `source macOS/.build-python/bin/activate` after the Mac build. The `scripts/offline` launcher and the desktop benchmarks require Linux. The commands below stay within the chosen environment.

On a Mac, disconnect and open **Settings → Model**. Choose a preset or **Compatible server** and enter the server's model ID. Start with labels. They include control names and details which can contain private information. Images add a picture of the chosen window. Check both the address and the data being shared before connecting.

For example, if you already run a Chat Completions server such as LM Studio or vLLM, check the configuration with its **full** URL and the exact ID shown by the server. This command makes no inference request.

```sh
python -m aftertouch doctor --config configs/compatible.toml \
  --model my-loaded-model --endpoint http://127.0.0.1:1234/v1/chat/completions \
  --output-format json --labels-only
```

The same startup options work with `check-model`, `serve` and `shell`. `--output-format schema` requests constrained output. Try `json` for a JSON-object server or `prompt` for a server without a structured-output option. All paths still parse and validate one proposal. Some models will fail this task. Use `--include-images` only with vision models and a window you are willing to share.

| Connection | Credential and boundary |
| --- | --- |
| Private Unix socket | `configs/chat-private.toml` uses `AFTERTOUCH_LLAMA_SOCKET` when set. No token, no IP transport. |
| Compatible URL | Use HTTPS or HTTP on `127.0.0.1` with an explicit port. No credentials, query string or fragment in the address. For an authenticated HTTPS server use `--use-chat-key` and supply `TANDEM_CHAT_API_KEY` through the environment. |
| Fixed provider | OpenRouter uses `OPENROUTER_API_KEY`, Anthropic uses `ANTHROPIC_API_KEY`, OpenAI uses `OPENAI_API_KEY` and Gemini uses `GEMINI_API_KEY`. Check model availability and provider terms. |

Keep keys out of commands, profiles and screenshots. No automatic fallback to another endpoint. See [security](../SECURITY.md) before authorizing any server, including a relay on your own machine.

### List models on this computer

On Mac, **Settings → Model → List models** asks one selected local server for model IDs. **Choose model** fills the ID field. Typing still works, even during a refresh. No choice starts a session. The command line has the same three paths. Run the one for your server.

```sh
tandem list-models private
tandem list-models ollama
tandem list-models compatible --endpoint http://127.0.0.1:1234/v1/chat/completions
```

* **Private** reads `/v1/models` over the same owner-only socket used by the bundled llama.cpp and private chat profiles. Set `AFTERTOUCH_LLAMA_SOCKET` to override `~/.local/share/aftertouch/local.sock`.
* **Ollama** asks `127.0.0.1:11434` for `/api/status`. Cloud use must be disabled before reading `/api/tags`. The adapter checks again before inference, including an alias check.
* **Compatible** accepts only the exact loopback URL shape above on ports 1024 through 65535. It reads `/v1/models` at that address. A loopback service can relay data elsewhere. Using the model still needs the normal sharing decision. Enter IDs for HTTPS, custom paths or authenticated servers manually.

The list is capped at 16 distinct short IDs and filters out some unsafe-looking entries. The source can name a model that is unloaded, remote or unsuitable. There is no automatic download, selection, credential, redirect, network scan or inference in this operation. A returned name proves only what the server advertised. Test a sample before sharing a window.

On Linux we checked the Swift client through its Python child against an IP-blocked llama.cpp server and a separate Ollama with cloud disabled. It listed `qwen3-vl-2b` and `qwen3-vl:4b-instruct` respectively. [Lookup tests](../tests/test_catalog.py) cover malformed replies, aliases, cookie and redirect refusal and the Unix socket. [The chooser tests](../macOS/Tests/BarCoreTests/ModelListTests.swift) also reject a stale menu selection.

### Try it before sharing a window

In **Settings → Model**, choose **Try on a sample**. Tandem asks which of three imaginary sliders could make colors pop. A match means the planner identified Saturation or proposed one step in the right direction. A server can speak the right protocol and still miss. The check never opens a desktop session, listens, or applies a proposal.

To rehearse locally with no provider, use `tandem check-model`. If you already run the server above, first inspect `doctor`. Then decide whether to send a sample. This command authorizes the specific URL **for this check only**.

```sh
tandem check-model --config configs/compatible.toml \
  --model my-loaded-model --endpoint http://127.0.0.1:1234/v1/chat/completions \
  --output-format json --labels-only --expect-sample labels \
  --consent http://127.0.0.1:1234/v1/chat/completions
```

* A labels check sends example control data and a question. An image check adds a generated 420 × 224 graphic. `--expect-sample labels` or `--expect-sample image` rejects a mismatch before the request. Use only a trusted profile and destination. Charges and retention rules can apply. Stopping a check cannot retrieve data already sent.
* `match` returns exit code 0. A miss, unusable reply, server error or timeout returns 1. A refused or invalid setup returns 2. The report contains a local explanation, duration and image flag. Provider replies stay out of the report.
* `check-model` supports the built-in request/response planners. A live media stream and a third-party plugin need separate checks. A single match says little about quality on your tasks. [Look at the broader trials](#when-the-model-should-ask).

**If a response looks valid but Tandem pauses**, the connection may have returned a proposal alongside an error, refusal, incomplete status or second command. The [adapter checks](decisions.md#can-a-complete-proposal-come-from-a-failed-generation) run before any proposal reaches the desktop. Use the sample to investigate. Changing the output format does not relax the checks.

## A private local server

After [installing the project](../README.md), use a trusted [llama.cpp](https://github.com/ggml-org/llama.cpp/releases/tag/b13302) build. Our CPU tests used `b13302` at `e80a04cbb` on Linux x86-64. Put `llama-server` on PATH or set `LLAMA_SERVER` to the full executable path. Select a supported build with Unix-socket serving. Each optional download uses a [pinned manifest](../scripts/weights.json). The default directory is `.weights`. Set `MODELS` to choose another location.

```sh
./scripts/provision vision --list
./scripts/provision vision
./scripts/offline ./scripts/provision vision --verify

./scripts/offline ./scripts/llama --metrics runs/guide-server.json -- \
  ./scripts/isolated python -m benchmarks.models \
  configs/llama-guide.toml configs/llama-sliders.toml \
  configs/llama-labels.toml configs/offline.toml \
  --unfamiliar --start 1200 --count 24 --output runs/guide
```

The command after `--` is a trusted local program, never model output. The launcher creates a new socket in a private directory, probes readiness, sets `AFTERTOUCH_LLAMA_SOCKET` for that program, and reaps its child. Use a fresh metrics filename for every run. CPU time and peak RSS cover the server process. Wall time also includes waiting for the GUI. Resource counts do not measure energy or cost.

On a Linux desktop with Xephyr, try a question about an unnamed slider.

```sh
./scripts/offline ./scripts/llama -- ./scripts/studio --config configs/llama-guide.toml
```

On macOS run `./scripts/llama` in its own terminal, then choose **Local guide** in the app. The default is `~/.local/share/aftertouch/local.sock`. Ctrl+C stops the server. Occupied paths, insecure containing directories and overlong socket paths are refused. Use `./scripts/provision vision --verify` without the Linux IP filter on macOS. A local server can read whatever context it receives. The wrapper strips inherited provider keys, disables server logs and the web UI, and starts in offline mode. It cannot police a replaced binary or guarantee secure erasure.

### What we measured

The [private Chat Completions run](../results/models/chat-private.json) used the same 2B model on a CPU, with labels only. All five practice documents matched on reopening. Four needed a correction in the disposable editor. Median session time was 10.71 s. Median model time was 2.18 s across 20 calls. These five trials test the adapter in one workflow.

```sh
./scripts/offline ./scripts/llama -- ./scripts/isolated python -m benchmarks.models \
  configs/chat-private.toml --start 1301 --count 5 --output runs/chat-private
```

In [96 runs](../results/models/unfamiliar-fresh.json) we randomized the visible labels, question, direction, magnitude, position, timing and profile order. The 24 seeds were fresh, drawn from the [same language family](../lab/variations.py) as the [development trials](../results/models/unfamiliar-direction.json). Each run used the real editor GUI, an unrelated intervention, stop and restore, then save and reopen. Speech and timing were scripted. The model was real. A wrong hint failed the task before control could follow. The test assumes the person recognizes that mistake.

| Path | Named | Described | Total exact | Median completion among completed runs |
| --- | ---: | ---: | ---: | ---: |
| Local commands | 12/12 | 1/12 | 13/24 | 2.30 s |
| General model with labels | 8/12 | 6/12 | 14/24 | 12.98 s |
| Constrained slider actions | 11/12 | 8/12 | 19/24 | 6.08 s |
| Model for finding controls only | 12/12 | 12/12 | 24/24 | 2.44 s |

The guide made **11 model calls** with median round trip 1.39 s. One described request also contained the exact control name. Every other step used local rules. Its 24 completion times include p95 3.93 s. Its cue took 274 ms at the median and 1.82 s at p95. Zero obsolete dispatches were recorded in all four arms. These are small, domain-specific samples. A system that mislabels a teaching cue can still mislead a person. Check the name before asking to move it.

For the original task compare both full model adapters. The server stays warm across seeds. Profile ordering varies by seed. No provider secrets or network are needed for the first pair.

```sh
./scripts/offline ./scripts/llama --metrics runs/vision-server.json -- \
  ./scripts/isolated python -m benchmarks.models \
  configs/llama.toml configs/llama-labels.toml --start 101 --count 5 --output runs/vision
```

| Local system | With JPEG and controls | With control labels alone |
| --- | --- | --- |
| [Qwen3-VL 2B, llama.cpp Q4_K_M](../results/models/llama-current.json) | 5/5, median 45.09 s | 5/5, median 11.16 s |
| [Qwen3-VL 4B, Ollama Q4_K_M](../results/models/ollama-current.json) | 5/5, median 187.08 s | 5/5, median 21.95 s |

JPEG trials were accessibility-assisted. The model had both modalities and could ignore an image. These runs do not measure pixel-only reasoning. The model sizes, protocols, caches and timeouts differ across systems. The [first 4B vision trials](../results/models/ollama-pairs.json) finished 0/5. The local wire schema now distinguishes a single step from a continuing movement. We also fixed stale readings and imposed a deadline on each accessibility operation. See the [intermediate results](../results/models/ollama-actions.json) and the [2B baseline](../results/models/llama-pairs.json).

### Why a small model gets a shorter menu

A [separate guided trial](../results/models/guide-review.json) asked “make it warmer then bring out the colors”. Real mouse and keyboard events operated the control bar. An external participant accepted a suggestion only if its name and exact value change matched the task. It saved, reopened and checked the pixels and settings. The first prompt produced two acceptable edits in 0/4 layouts. A short slider menu improved that to 3/4. On the miss it proposed Warmth again. Sorting names independently of screen position brought the same layouts to 4/4. Eight more runs on new placements also passed. One sentence and one editor cannot establish general accuracy.

For supported label-only local planners, a guided change can use this short menu. Other tasks receive the general proposal format. Known contradictory control names or directions can cause a handoff. Explicit clauses get independent context. Open-ended tasks carry up to four previous suggestions. No model can accept an edit.

```sh
./scripts/offline ./scripts/isolated python -m lab.guide
./scripts/offline ./scripts/llama -- ./scripts/isolated python -m lab.guide \
  --config configs/chat-private.toml --seed 1602
```

### Ollama

The Ollama adapter uses native `/api/show` and `/api/chat` with JSON format constraints. Only a local loopback port is supported. Use an **independent local server** with cloud features disabled and a previously downloaded model. Check the model digest when replicating experiments. A tag can move. The IP-blocked launcher and the private practice bar exclude even loopback TCP. The following lab command therefore uses a separate network setting.

```sh
# First terminal. Only start a new instance when the port is available.
OLLAMA_HOST=127.0.0.1:11434 OLLAMA_NO_CLOUD=1 ollama serve

# Second terminal. The pull requires a network connection once.
ollama pull qwen3-vl:4b-instruct
./scripts/isolated python -m benchmarks.models \
  configs/ollama.toml configs/ollama-labels.toml --start 101 --count 5 --output runs/ollama
```

We used Ollama `0.40.22`, main layer `3a859c4dca6883593e389a08987f04762f2a374d475cabc1538360473a72b1da` and projector `70ac570fd36b65a64fbb99883c34d5196368c1cf8f63d8402802a34a0ed2b363`. Server tracing during the local test found only loopback destinations, including a local resolver. This is weaker evidence of isolation than the IP-denied llama.cpp run. The adapter rejects declared remote aliases. A misconfigured local proxy can still forward data.

### Small models

The [experimental profiles](../benchmarks/profiles) use `--weights smol256`, `--weights smol500` or `--weights qwen05` with matching provisioning groups. Try one at a time.

```sh
./scripts/provision smol256
./scripts/offline ./scripts/llama --weights smol256 -- \
  ./scripts/isolated python -m benchmarks.models \
  benchmarks/profiles/smol256-labels.toml --count 5 --start 101 --output runs/smol
```

Comparing selection before and after adding examples using unrelated controls, [2B with labels](../results/models/qwen2b-examples.json) finished 5/5 with a median 523 ms round trip per model call. [SmolVLM 256M](../results/models/smol256-examples.json) finished 0/5, [SmolVLM2 500M](../results/models/smol500-examples.json) 0/5 and [Qwen2.5 0.5B](../results/models/qwen05-examples.json) 1/5. Faster invalid decisions do not help someone finish an edit. These results reflect this particular prompt, quantization and protocol only.

### When the model should ask

We also tested [40 requests](../benchmarks/suggestions.py) against four synthetic control lists for pictures, audio, typography and view controls. We ran real model inference with networking blocked. There was no desktop or approval. Scoring requires a matching control **and** the requested delta for an edit, a matching cue for a pointing request, and no cue or edit for underspecified or unrelated requests.

| Configuration | Edits matched | Cues matched | Appropriately withheld |
| --- | ---: | ---: | ---: |
| Local commands, initial | 14/18 | 9/9 | 13/13 |
| Private Qwen 2B, initial | 14/18 | 9/9 | 5/13 |
| Local commands with revised interpretation | 18/18 | 9/9 | 13/13 |
| Private Qwen 2B with independent direction checks | 15/18 | 9/9 | 13/13 |
| Same with shorter menus on recognized effects | 17/18 | 9/9 | 13/13 |

“Make the music quieter” initially offered to lower Exposure. A separate local interpretation must now identify the same slider and direction before offering an edit. The final model still missed “brighten this photo”. This is the [development set used for iteration](../results/models/suggestions.json). A perfect row here cannot establish how the system handles new requests.

```sh
./scripts/offline python -m benchmarks.suggestions
./scripts/offline ./scripts/llama -- python -m benchmarks.suggestions --config configs/chat-private.toml
```

We repeated the 40 requests using the private Chat Completions adapter with a narrower menu of allowed suggestions. The [format comparison](../results/models/setup.json) shows why changing model or API format deserves its own test. With schema output, 17/18 edits, 9/9 cues and 13/13 abstentions matched. JSON and prompt output each got 12/13 abstentions. Both pointed to Zoom for a “wider lens”. In seven separate sample checks on the same server, five identified Saturation. Inspect a match before trusting a model with a new task.

### A question you can answer without knowing the tool name

A model guessed Exposure when asked to improve a picture. There was no evidence the person wanted to change the light. For recognized vague requests, Tandem now checks the specificity of proposed highlights and edits. On a stable view with several known effects you can choose which one to explore or describe a different goal. The names come from [the local vocabulary](../aftertouch/explore.py). A choice requests one explanation. It cannot apply a change or accept a review.

[Five real desktop selections](../results/models/topics.json) reached their intended explanations without a second request for the choice. With the [local weights and llama.cpp installed](#a-private-local-server), run the model path in the Linux lab.

```sh
./scripts/offline ./scripts/llama -- \
  ./scripts/isolated python -m lab.guide --topics --config configs/chat-private.toml
```

### Finding a tool in unfamiliar software

Try the [teaching benchmark](../benchmarks/wayfinding.py) with and without a model. It uses shuffled synthetic button names. No clicks are possible. A correct response either points to the expected control or asks when the goal is ambiguous or the tool is absent.

```sh
./scripts/offline python -m benchmarks.wayfinding
./scripts/offline python -m benchmarks.wayfinding --transfer
./scripts/offline ./scripts/llama -- python -m benchmarks.wayfinding \
  --config configs/chat-private.toml --transfer
```

On the 36 examples used to develop the vocabulary, the rules and Qwen3-VL 2B both got 24/24 cues and 12/12 questions. [A different set of 20 requests](../results/models/finding.json) used calendar, drawing, file and presentation tools. These examples have been inspected. They cannot predict a population success rate.

| Same 20 requests, teaching only | Right control / 12 | Correct question / 8 | Wrong cue | Missed cue | Median per turn |
| --- | ---: | ---: | ---: | ---: | ---: |
| Local commands | 0 | 8 | 0 | 12 | 2.7 ms |
| Qwen3-VL 2B | 10 | 6 | 3 | 1 | 538 ms |
| Qwen2.5 0.5B | 4 | 2 | 11 | 3 | 229 ms |
| SmolVLM2 500M | 4 | 1 | 13 | 2 | 203 ms |

The 2B model pointed to Monthly for “the next seven days”, volunteered Monthly for “change my calendar view”, chose Ellipse for “start drawing” and missed Notes. An earlier run gave seven wrong cues and three unusable replies. Times include checking the latest synthetic view on Linux CPU, excluding server startup. The label-only private server used llama.cpp with IP blocked. Compare [real window lessons](try.md#find-a-tool-in-another-program) separately.

### Asking for help in a real spreadsheet

[Try the exercise](try.md#total-a-column-in-gnumeric). The [benchmark](../benchmarks/workbook.py) asks short questions inside an isolated X11 desktop running Gnumeric. The approved inputs are the questions and the visible names of toolbar buttons and menu headings. The guide can show a cue or ask a question. All trials leave the workbook unchanged. They never grant input.

The first 12 requests asked for eight buttons and four questions. A general prompt sent the first 40 of 54 controls. Qwen3-VL 2B found **one** button. With a complete, validated list of choices it found **eight**, but guessed Format for “show two decimal places”. Tandem now asks which direction to go. The planner can resolve a familiar first question locally, so a turn can use a planning slot without performing inference.

The [earlier trials](../results/models/workbook-iterations.json) also show why a label is not enough. “Find the button for making an oval” pointed at a control literally called **Button**. The model sometimes mistook leaning letters for left alignment and sorting by price for a request to put low prices first. We added local checks and replayed all three sets.

| [48 requests on one sheet](../results/models/workbook.json) | Right tool / 30 | Correct question / 18 | Wrong cue | Missed cue | Median turn | Slowest turn |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Built-in commands | 22 | 18 | 0 | 8 | 52 ms | 0.17 s |
| Qwen3-VL 2B, llama.cpp | 27 | 18 | 0 | 3 | 58 ms | 7.21 s |
| Same model, private Chat Completions | 27 | 18 | 0 | 3 | 63 ms | 0.68 s |
| Qwen2.5 0.5B | 24 | 11 | 10 | 3 | 63 ms | 3.31 s |
| SmolVLM2 500M | 22 | 9 | 16 | 1 | 78 ms | 3.13 s |

These are development examples in English. We read all the results and tuned on this set. A correct question means the guide paused without pointing when the expected tool was ambiguous or absent. A broad menu guess counts as wrong. All four model profiles completed **17 inferences** apiece. The rest used local checks. The median includes those fast paths. The private Chat Completions run used the same already-warm server after llama.cpp. These timings cannot establish an advantage for one protocol.

The 2B model still missed “what all the baskets come to”, “half as fifty percent” and “a pointy line”. For this exercise, start with built-in commands. The two smaller models frequently guessed unrelated tools. A wrong cue here cannot send input.

Repeat on Linux with [Gnumeric installed](testing.md#install-on-linux). The second command requires the [local server and weights](#a-private-local-server). Use a new output file on each run.

```sh
mkdir -p runs
./scripts/offline ./scripts/isolated python -m benchmarks.workbook configs/offline.toml \
  --suite mixed --output runs/sheet-local.json
./scripts/offline ./scripts/llama -- ./scripts/isolated python -m benchmarks.workbook \
  configs/llama-labels.toml configs/chat-private.toml --suite mixed --output runs/sheet-2b.json
```

The suites are `development`, `transfer` and `mixed`. The last two names record the original split. They are now all familiar to us. For the two smaller models, pass `--weights qwen05` or `--weights smol500` to `./scripts/llama` and use the corresponding [Qwen](../benchmarks/profiles/qwen05-general.toml) or [SmolVLM2](../benchmarks/profiles/smol500-general.toml) profile in place of the 2B profiles.

## Explicit remote tests

Hosted providers have only been tested locally. The [Chat Completions and Messages checks](../tests/test_chat.py), [contract tests](../tests/test_adapters.py) and [live media tests](../benchmarks/media.py) used local protocol peers. Check current model availability, provider data terms and price before use. The SDK uses bounded messages, time limits and local request budgets. These cannot guarantee remote retention, immediate upstream cancellation or a monetary ceiling.

A one-turn smoke test shares a synthetic editor view and asks for a cue with editing disabled. Each command below is a **separate opt-in** that can incur charges. Only run it in an environment already authorized for that provider. Keep credentials out of shell history and source files. The environment variables are `OPENAI_API_KEY` and `GEMINI_API_KEY` respectively.

```sh
./scripts/isolated python -m lab.hosted responses \
  --consent https://api.openai.com/v1/responses --allow-provider-charges

./scripts/isolated python -m lab.hosted gemini \
  --consent wss://generativelanguage.googleapis.com \
  --allow-provider-charges --include-synthetic-audio
```

The Gemini turn uses a live connection, explicit activity boundaries, a bounded PCM queue and the freshest eligible picture. The tool call has to correlate with the addressed request. Untrusted audio, audio transcriptions and provider text cannot authorize work. In-flight frames may have already left the device when a turn is cancelled.
