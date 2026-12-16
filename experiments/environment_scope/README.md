# Synthetic environment binding

A narrow wrapper around the existing typed-anchor gate. The original code and
its previous test results are unchanged. This experiment takes two separately
supplied typed declarations, compares exact environment IDs, and then calls
the existing gate (service, metric, revision, eligibility and role checks).

`bind_scope(record, candidate, scope, source_declaration)` takes the existing
record and candidate, a `scope` with expected `service`, `metric` and
`environment`, and a separate trusted fixture declaration with exactly
`source_id`, `revision` and `environment`. IDs are the fixed synthetic
labels `development`, `staging` and `production`. Nothing is trimmed,
normalized, defaulted, or inferred from prose or file names. An unknown
value is never acceptable, even if both declarations repeat it. Missing,
unsupported, mismatched and unbound declarations yield `needs_review` and
a categorical reason. Only exact equality on a declaration bound to this
record allows the unchanged typed gate to run.

The declaration's ID and revision label tie it to the supplied record.
They do not authenticate the declaration or place the environment inside
the text digest. An agreeing pair of untrue declarations can agree; this is
neither authorization, proof of a real environment, nor evidence of truth.

```sh
python -m unittest discover -s experiments/environment_scope -q
```

The invented developer fixture holds source text, revision and anchors fixed,
changes only declared environment, and demonstrates the previously unguarded
case. It is not a held-out result. There is no runtime, service call, model,
dependency, network or execution integration.
