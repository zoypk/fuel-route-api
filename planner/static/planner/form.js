"use strict";
(() => {
  const form = document.getElementById("route-form");
  if (!form) return;
  const field = (id) => document.getElementById(id);
  const status = field("status");
  const button = field("submit");
  let pending = false;
  field("swap-locations").addEventListener("click", () => {
    const before = field("start").value;
    field("start").value = field("finish").value;
    field("finish").value = before;
    field("start").focus();
  });
  fetch("/ready/", {headers: {Accept: "application/json"}, signal: AbortSignal.timeout(8000)})
    .then(async (response) => {
      const data = await response.json();
      const target = field("readiness-summary");
      if (data.data_mode === "synthetic-demo") {
        target.textContent = "Synthetic fixture data. Not real station coverage.";
      } else if (data.dataset && data.checks?.prices) {
        const count = Number(data.dataset.located_stations || 0).toLocaleString();
        const total = Number(data.dataset.stations || 0).toLocaleString();
        target.textContent = `${count} of ${total} stations have coordinates. ${data.ready ? "Local prerequisites available." : "Some local prerequisites are missing."}`;
      } else {
        target.textContent = "Dataset not ready. Run the documented data-preparation command.";
      }
    }).catch(() => { field("readiness-summary").textContent = "Readiness could not be checked. Open the report for details."; });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (pending || !form.reportValidity()) return;
    const corridor = Number(field("corridor").value);
    const maximum = Number(field("max-corridor").value);
    status.className = "";
    if (maximum < corridor) {
      status.className = "error";
      status.textContent = "Maximum corridor must be at least the initial corridor.";
      field("max-corridor").focus();
      return;
    }
    const payload = {
      start: field("start").value.trim(), finish: field("finish").value.trim(),
      initial_fuel_gallons: Number(field("initial").value),
      corridor_miles: corridor, max_corridor_miles: maximum,
    };
    if (field("initial-price").value !== "") payload.initial_fuel_price_usd_per_gallon = Number(field("initial-price").value);
    pending = true;
    button.disabled = true;
    form.setAttribute("aria-busy", "true");
    status.textContent = "Calculating your route and checking reachable fuel stops…";
    try {
      const response = await fetch("/api/v1/routes/", {
        method: "POST", headers: {"Content-Type": "application/json", Accept: "application/json"},
        body: JSON.stringify(payload), signal: AbortSignal.timeout(120000),
      });
      let result;
      try { result = await response.json(); } catch { throw new Error("The server returned an unreadable response. Please try again."); }
      if (!response.ok) {
        const id = result.error?.request_id || result.request_id;
        throw new Error((result.error?.message || "The route could not be planned.") + (id ? ` Request: ${id}` : ""));
      }
      // Only a same-origin saved-map path may be used as a navigation target.
      if (typeof result.map_url !== "string") throw new Error("The response did not contain a saved map URL.");
      const destination = new URL(result.map_url, window.location.href);
      if (destination.origin !== window.location.origin || !/^\/maps\/[0-9a-f-]+\/?$/.test(destination.pathname)) {
        throw new Error("The server returned an invalid saved-map link.");
      }
      window.location.assign(destination.href);
    } catch (error) {
      status.className = "error";
      status.textContent = error.name === "TimeoutError" ? "The request timed out. Try again; repeat requests can reuse cached routing data." : error.message;
      status.focus();
    } finally {
      pending = false;
      button.disabled = false;
      form.removeAttribute("aria-busy");
    }
  });
})();
