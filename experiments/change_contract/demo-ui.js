function startDemo(cases, evaluator) {
  const $ = (id) => document.getElementById(id);
  const scenario = $("scenario");
  const button = $("export");
  const verdict = $("verdict");
  const labels = {
    verified: "Verified by the supplied evidence",
    contradictory: "Evidence does not support the contract",
    indeterminate: "Not enough eligible evidence",
  };
  const make = (tag, text) => {
    const node = document.createElement(tag);
    node.textContent = text;
    return node;
  };
  let dossier;
  function refresh() {
    button.disabled = true;
    dossier = undefined;
    $("contract").replaceChildren();
    $("results").replaceChildren();
    $("observations").replaceChildren();
    try {
      const fixture = cases[Number(scenario.value)];
      const result = evaluator(fixture);
      const c = fixture.contract;
      for (const [label, value] of [
        ["Change", c.change_id],
        ["Targets", c.targets.join(", ")],
        ["Expected version", c.version],
        ["Contract frozen", c.frozen_at],
        ["Change started", c.started_at],
        ["Change complete", c.completed_at],
        ["Review cutoff", c.reviewed_at],
        ["Freshness limit", c.max_age_seconds + " seconds"],
      ]) $("contract").append(make("dt", label), make("dd", value));
      $("contract").append(
        make("dt", "Evidence rule"),
        make("dd", "Match the change, target and version; require a fresh post-change observation received by review."),
      );
      if (result.reason === "invalid_contract") {
        $("results").append(make("li", "Invalid contract: it must be frozen before the change starts."));
      }
      for (const item of result.targets) {
        const row = make("li", "");
        row.append(make("strong", item.target + " · " + labels[item.status]));
        row.append(make("p", item.reason.replaceAll("_", " ")));
        row.append(make("p", item.observation_ids.length ? (item.status === "indeterminate" ? "Excluded references: " : "References: ") + item.observation_ids.join(", ") : "No qualifying reference."));
        $("results").append(row);
      }
      for (const o of fixture.observations) {
        const row = make("li", "");
        row.append(
          make("strong", o.id + " · " + o.target + " · " + o.outcome),
          make("p", "Change " + o.change_id + " · version " + o.version),
          make("p", "Measured " + o.measured_at + " · received " + o.received_at),
        );
        $("observations").append(row);
      }
      if (!fixture.observations.length) $("observations").append(make("li", "No observations supplied."));
      verdict.dataset.state = result.verdict;
      verdict.textContent = labels[result.verdict];
      dossier = {
        schema: "target.change-contract.demo.v1",
        synthetic_only: true,
        authenticated: false,
        omissions: ["No production execution or telemetry", "No signatures or independent completeness guarantee"],
        scenario: fixture,
        evaluation: result,
      };
      button.disabled = false;
    } catch {
      verdict.dataset.state = "indeterminate";
      verdict.textContent = "Scenario could not be evaluated; no decision or dossier is available.";
    }
  }
  for (const [index, fixture] of cases.entries()) {
    const option = make("option", fixture.title);
    option.value = String(index);
    scenario.append(option);
  }
  scenario.addEventListener("change", refresh);
  button.addEventListener("click", () => {
    if (!dossier) return;
    const url = URL.createObjectURL(new Blob([JSON.stringify(dossier, null, 2) + "\n"], { type: "application/json" }));
    const anchor = make("a", "");
    anchor.href = url;
    anchor.download = "target-review-dossier.json";
    document.body.append(anchor);
    anchor.click();
    anchor.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });
  refresh();
}
