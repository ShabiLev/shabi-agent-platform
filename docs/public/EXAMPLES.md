# Example projects (PUBLIC PREVIEW)

The `examples/` folder holds project adapters (`.shabi/project.yaml`) that show how different kinds of projects connect to the platform. They are configuration examples: not running applications, not benchmarks, and not evidence that any AI harness works on that kind of project. Hosts, paths and URLs in them are placeholders.

| Example | Project type | What it shows |
|---|---|---|
| `web-automation` | web, QA automation | Playwright end-to-end tests with cross-browser verification in CI |
| `api-batch-runner` | automation, API | scheduled or CI batch API checks with response validation |
| `mobile-automation` | mobile, QA automation | Appium/ADB device tests on emulators and phones |
| `android-message-reader` | mobile, Android | an Android app with text-to-speech, Bluetooth and Hebrew/English layout |
| `sql-metabase-reporting` | data, reporting | SQL KPI reporting with dashboards and scheduled HTML email reports |
| `mongo-reporting` | data, backend | database export and reporting pipelines |
| `golden-data-drift` | data quality | baseline snapshots and drift detection |
| `ai-academy` | AI, education | a multi-agent learning platform |
| `flowproof` | web, AI, QA platform | a QA platform adapter (FlowProof is an independent release gate when enabled) |
| `agent-platform-self` | agent system | the platform used on itself |
| `factory` | agent factory | three JSON requests (QA/release, business-analyst and research teams) for the agent factory to draft a team; drafts are inert until a reviewer promotes them |

## Try one safely (tested)
On 2026-12-01 (Windows 11, Python 3.13.13) this sequence ran in a scratch folder with the `web-automation` example: `shabi validate` printed PASS and `shabi plan "add a login end-to-end test"` printed a plan (classification `autonomous`, risk `low`, workflow `feature`).
```bash
mkdir -p <scratch>/.shabi
cp examples/web-automation/.shabi/project.yaml <scratch>/.shabi/project.yaml
cd <scratch>
shabi validate
shabi plan "add a login end-to-end test"
```
Nothing is written to your own project unless you run `shabi init --apply` there. The plan is a plan: no browser or test is run.

## Owner review pending before publication
Several examples reflect the maintainer's own work domains (Hebrew right-to-left reports, SQL and Mongo reporting). The files contain placeholders only, but a final confirmation that no employer-specific detail remains is still outstanding; until then, treat these as illustrative.
