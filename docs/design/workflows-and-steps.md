# Workflows and steps

Workflow execution: executor, host API, built-in and program steps, triggers.

Moved verbatim from CLAUDE.md; the rules an agent needs before touching any file stay there.

### Workflows and steps

- `executor.run()` commits nothing; both drains run it inside `AppContext.all_or_nothing()` and commit once, so a failed run keeps none of its writes.
- **A step reads the project live only through its socket** (`workflows/step_find.py`), when it says `lookups: true`: the run's own context answers, read only, so its account's permissions apply.
- Built-in steps (`workflows/builtins/`): each a `step.yaml` (its whole contract; no second copy) and a `step(call)` function. They are task documents like any step's, run by `InProcess` in civex's own process, never by a host's runner. Custom code is `run:` steps and shared steps only.
- **Saving** (`workflows/pending.py`): `civex/save` is the only writer. It queues what it was given; `Pending.save` saves every Save together when the last step finished, in one transaction and one history batch, through `RowSaver` -> `WorkflowContext` -> `RecordService`. No step sees the run's own Saves. A run with `permissions.review` is saved, undone, and its changes kept for approval. `tests/workflows/test_one_path.py` fails on a second way to run a step or write a record.
- **Provenance**: `step_executions.provenance` holds the task document's hash, the chunks, the phases and what the step read live (`note_lookup`: verb, query, rows, hash of the answer).
- **Shared steps** (`workflows/interface.py`): `uses: ./steps/<name>@sha256:...` runs the `run` line of that folder's `step.yaml`, with the folder's files as its own.
- A run's files are in one run folder outside the project (`workflows/run_folder.py`), gone when it ends.
- Triggers: `trigger_for_record()`. On create, `record_updated` fires only with non-null fields in `changed_fields`. `changed` is computed from stored values, never the response form (derived `resolved_filename` once made a file-watching workflow re-trigger itself on every save).
- Manual inputs: `inputs:` are ports given at the start (`initial_outputs["__input__"]`), by name.
- **One way to run a step** (`workflows/contract.py`): the executor builds a task document (`task_doc`: command, environment, `env`, inputs by hash with their paths, outputs, limits; plain data, no path of a machine) and hands it to `StepRunner.run_tasks(docs, desk)` (`Project.step_runner`, else `step_runner.LocalStepRunner`). A runner puts the inputs at their paths, runs the command and leaves `out/`; it decides nothing, and host-specific confinement stays out of civex. `CONTRACT_ENV` is every variable of civex's a step sees. `golden_task()` is the fixture every runner's tests run: change the document and rewrite it (`CIVEX_WRITE_GOLDEN=1`, `tests/workflows/test_contract.py`).
- **Ports** (`workflows/ports.py`): what a step gets is in `in/`, what it gives in `out/`: a Table is `<name>.csv` + `<name>.types.csv`, Files a folder, a Value `<name>.txt`. The run's `PortStore` keeps their files by sha256; a step's row keeps only a summary (`ports.summary`). A step that needs a port of a skipped step is skipped too.
- **One execution path**: `workflows/run.py::process_job` runs a claimed job and records its outcome; the local drain (`server/background.py`), the CLI (`prepare_context`) and a host (`run_pending(project, workflows=, place=)`) share it. A host passes definitions in (no folder); permissions/actor are the project's, so writes are checked like any request. A run about many records is one run of every step on all of them. Run reads: `GET /runs` (feature `workflow_runs`), derived from the job row (`WorkflowJobDTO.duration_seconds/records_touched/batch_size`).
- `AutomationConfig.paused` is the kill switch; `WorkflowJobService` is its one decision point. Every drain must pass `WorkflowContext.job_depth` (chains stop at `MAX_JOB_DEPTH`).
- `civex/save` (files) refuses to guess: files with one key are all left out, and said.
- `utils/runNarrative.runProblems` (frontend) is the one rule for "finished with problems"; a new plugin output meaning "left something undone" belongs there.

Built-in steps (`GET /steps`): `civex/records`, `civex/table`, `civex/value_from_filename`, `civex/save`.
