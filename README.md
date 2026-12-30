# Intelligent Incident Analysis Platform

An incident management system for a small Docker shop. It reads the shop's logs and metrics, notices when something breaks, works out which service started it, suggests recovery steps, and writes the postmortem. A local language model writes the summary. Nothing leaves your machine.

To check that it works, the lab breaks its own services on purpose and compares what was detected with what was really injected.

**[Open the recorded dashboard](https://gauthaminp.github.io/intelligent-incident-analysis-platform/)** to replay a real run in the browser, with nothing to install.

![Dashboard during an incident](docs/dashboard.png)

## Results

The [recorded run](recordings/latest.json) lasted 33 minutes. Each of the ten scenarios below ran twice, in random order, for 45 to 70 seconds, with randomized strength.

| Measure | Result |
|---|---|
| Injected failures detected | 16 of 16 |
| Right root cause | 16 of 16 |
| Right failure type | 16 of 16 |
| False alarms during 4 harmless events | 0 |
| Median time from injection to detection | 10 seconds |
| Median time from injection to recovery | 81 seconds, including the time each failure was held |

See [Limits](#limits) for what these numbers do and don't show.

## Run it

You need Docker Engine 25 or newer with Compose, about 4 GB of free memory, about 15 GB of disk (most of it the Ollama image), and Python 3.10 or newer for the lab scripts, which use only the standard library.

```bash
docker compose up -d --build
```

The first start downloads the images and a 1 GB language model. Incidents get a plain template summary until the model is ready.

| What | Where |
|---|---|
| Incident dashboard | http://localhost:8080 |
| API docs | http://localhost:8080/docs |
| Grafana | http://localhost:3000 |
| Prometheus | http://localhost:9090 |

Now break something and watch the dashboard:

```bash
python lab/inject.py --only cache_outage   # one failure, about two minutes
python lab/inject.py --rounds 2            # every scenario twice, about half an hour
python lab/evaluate.py                     # score the last run
```

To use another [Ollama model](https://ollama.com/library), set `OLLAMA_MODEL` before starting. The results above use the default, `qwen2.5:1.5b`.

## How it works

```mermaid
flowchart LR
  subgraph shop [Test services]
    loadgen --> gateway --> orders
    orders --> inventory --> redis[(redis)]
    orders --> payments
    orders --> postgres[(postgres)]
  end
  inject[lab/inject.py] -. breaks .-> shop
  shop -- metrics --> Prometheus
  shop -- logs --> Alloy --> Loki
  Prometheus --> analyzer
  Loki --> analyzer
  analyzer <--> Ollama
  analyzer --> dashboard[Dashboard and postmortems]
  Prometheus --> Grafana
  Loki --> Grafana
```

Every five seconds the analyzer takes these steps:

1. **Collect.** Read request rate, error rate, p95 latency and health from Prometheus, and error lines from Loki.
2. **Categorize.** Sort each error into connection, timeout, resource exhaustion, authentication, application error or upstream error, and group repeats of the same message.
3. **Detect.** Apply four rules: a node is down, more than 5% of requests fail, p95 latency is above one second, or a service logs ten or more errors in 30 seconds. A rule must hold for two checks in a row.
4. **Correlate.** Collect the signals into one incident, because one broken service makes its callers look broken too.
5. **Find the root cause.** Score every node on its own health, the errors that point at it, and whether its dependencies are healthy. The dashboard shows the evidence behind each score.
6. **Classify severity.** SEV1 to SEV4, from the share of customer requests that failed.
7. **Recommend.** Look up recovery steps in [a runbook file](analyzer/analyzer/runbook.yaml).
8. **Summarize.** Ask the Ollama model for a summary and an impact statement.

The incident closes after four clean checks, and its postmortem can be downloaded as Markdown.

### What the language model may do

It only writes prose. The root cause, severity and recovery steps are decided before it runs, so a bad answer cannot send anyone to the wrong service. Each summary is checked before it is shown: it must name the root cause, every number in it must appear in the measured facts, and it may not speculate or claim a fix that nobody made. After three failed attempts a template is used.

These checks catch invented numbers, not every misreading. A small model can still put a correct number in the wrong sentence.

## Failure scenarios

| Scenario | What happens | Expected finding |
|---|---|---|
| `payments_outage` | The payments container is stopped | payments, outage |
| `database_outage` | Postgres is stopped | postgres, outage |
| `cache_outage` | Redis is stopped | redis, outage |
| `payments_latency` | Payments takes 2 to 3 seconds, longer than its caller waits | payments, latency |
| `inventory_latency` | Inventory is slow, but no request fails | inventory, latency |
| `inventory_bug` | Some requests hit an unhandled `KeyError` | inventory, application error |
| `connection_leak` | Orders takes database connections and never returns them | orders, resource exhaustion |
| `expired_credentials` | The card acquirer rejects the payments API key | payments, authentication |
| `bad_requests` | Clients send invalid orders | no incident |
| `mild_slowdown` | Payments is a little slower, within limits | no incident |

A connection leak and a database outage produce the same "couldn't get a connection" error in orders. The analyzer tells them apart by checking whether Postgres still answers.

## Limits

- The rules and the scenarios were designed together, so the scores show that the pipeline works on these failures. They don't predict accuracy on failures it has never seen.
- Only one incident is open at a time. Two unrelated failures that overlap would be merged into one.
- Rates are measured over 30 seconds, so recovery is noticed up to 30 seconds late.
- The service map is written by hand in [topology.yaml](analyzer/analyzer/topology.yaml).

## Development

```bash
pip install -r requirements-dev.txt
pytest && ruff check .
```

```
services/    the shop: gateway, orders, inventory, payments and a load generator
analyzer/    the platform: pipeline, API and dashboard
lab/         failure injection, evaluation and the static site build
infra/       Prometheus, Loki, Alloy and Grafana configuration
recordings/  the run shown on the public dashboard
```

To replace the public recording, run `python lab/evaluate.py --record recordings/latest.json` and push. The Pages workflow does the rest.

## Next steps

- Run recovery steps from the dashboard after a person approves them
- Track several incidents at once
- Read the service map and health from Kubernetes
