# Change contract lab

From the repository root, build a self-contained HTML file using the installed Node.js (no dependencies):

```sh
node experiments/change_contract/build-demo.mjs /tmp/target-change-demo.html
```

Open that file directly in a modern browser. No server, internet access,
production connections, or credentials are needed. The output path must not
exist (the builder will not overwrite a file).

Switch between the synthetic scenarios, inspect the pre-change contract and
the observations, then download an unsigned JSON reviewer dossier. Rejected
references are not proofs. The dossier carries only the chosen synthetic
fixture and the deterministic verdict; it is not an authentic audit record.
