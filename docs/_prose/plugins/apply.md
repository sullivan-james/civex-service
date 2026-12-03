# `civex.apply@1`  (Save to record)

Save to the record what the code steps above it made. A code step only proposes
changes (in `changes.json`); nothing is written until the workflow reaches this
step. It then writes them for each record, with the same checks and history as
any other edit. A record whose run failed before this step saves nothing.

The builder adds this step after code steps that change records, and before a
built-in step that needs to see those changes. A workflow saved without one gets
it when it is loaded: after the code steps that come before a built-in, and at the
end when a code step is last.

<!-- civex:tables -->

```yaml
- id: classify
  file: classify.py

- id: apply
  plugin: civex.apply@1
```
