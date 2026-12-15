"use strict";
(() => {
  const plan = JSON.parse(document.getElementById("plan-data").textContent);
  const tiles = JSON.parse(document.getElementById("tile-config").textContent);
  const text = (id, value) => { document.getElementById(id).textContent = value; };
  const stopDetail = stop => `${Number(stop.gallons_to_buy).toFixed(2)} gal · $${stop.cost_usd}${stop.price_estimated ? " estimated" : ""}`;
  const synthetic = plan.demonstration && plan.demonstration.mode === "synthetic";
  text("route-title", `${plan.start.label} → ${plan.finish.label}`);
  text("spend", `$${plan.fuel.total_money_spent_usd}`);
  text("consumption-cost", plan.fuel.total_fuel_consumption_cost_usd === null ? "Not valued" : `$${plan.fuel.total_fuel_consumption_cost_usd}`);
  text("distance", `${plan.route.distance_miles.toLocaleString(undefined, {maximumFractionDigits: 1})} mi`);
  text("stops", plan.fuel_stops.length);
  text("consumed", `${Number(plan.fuel.consumed_gallons).toFixed(1)} gal`);
  text("cost-explainer", "Trip purchases exclude prepaid starting fuel. Consumption cost includes starting fuel only when its price is supplied.");
  const estimated = plan.fuel.includes_estimated_prices;
  const comparison = plan.purchase_comparison;
  if (comparison && Number(plan.fuel.purchased_gallons) > 0) {
    document.getElementById("purchase-comparison").hidden = false;
    const savings = Number(comparison.savings_usd);
    const heading = comparison.includes_estimated_prices ? "Estimated savings" : "Savings";
    text("comparison-title", savings > 0 ? `${heading}: $${comparison.savings_usd}` : "Purchase comparison");
    text("comparison-summary", `$${comparison.optimized_money_spent_usd} optimized purchases versus $${comparison.baseline_money_spent_usd} for the fill-at-each-stop baseline.${savings <= 0 ? " No saving after receipt rounding." : ""}`);
  }
  if (estimated) {
    text("spending-label", "Estimated purchases");
    text("consumption-label", "Estimated consumption cost");
  }
  text("full-cost", plan.fuel.total_fuel_consumption_cost_usd === null ? "Starting fuel price not supplied" : `${estimated ? "Estimated" : "All consumed fuel:"} $${plan.fuel.total_fuel_consumption_cost_usd}`);
  text("coverage", `${plan.dataset.located_stations.toLocaleString()} of ${plan.dataset.stations.toLocaleString()} source stations have coordinates (${plan.dataset.coverage_percent}%). This is not a nationwide coverage guarantee.`);
  if (plan.attribution) text("attribution", plan.attribution.join(" · "));
  text("metrics", `${plan.metrics.routing_network_calls} routing call(s) · ${plan.metrics.routing_cache_hits} routing cache hit(s) · ${plan.metrics.geocoding_network_calls} geocoding calls.${plan.metrics.itinerary_cache_hit ? " Completed itinerary cache hit." : ""} Browser map assets and tiles are additional.`);
  if (synthetic) {
    text("route-kicker", "SYNTHETIC DEMONSTRATION · NOT FOR NAVIGATION");
    const banner = document.getElementById("demo-banner");
    banner.hidden = false;
    banner.textContent = plan.demonstration.framework_executed === false
      ? "STATIC UI PREVIEW · Production planner output with synthetic roads/data. Django endpoints were NOT executed."
      : "SYNTHETIC DEMO · Invented roads, stations, prices and geography. Not a real journey.";
  }
  document.getElementById("json-link").href = plan.result_url;
  for (const warning of plan.warnings) {
    const p = document.createElement("p"); p.textContent = warning;
    document.getElementById("warnings").appendChild(p);
  }
  const stopNames = new Map();
  const tbody = document.getElementById("stop-rows");
  const columnLabels = [...tbody.closest("table").querySelectorAll("thead th")]
    .slice(1).map(header => header.textContent.trim());
  for (const stop of plan.fuel_stops) {
    const row = document.createElement("tr");
    row.dataset.fuelStop = "";
    row.setAttribute("role", "row");
    const first = document.createElement("td");
    first.setAttribute("role", "cell");
    const name = document.createElement("span");
    name.textContent = `${stop.sequence}. ${stop.name}`;
    first.appendChild(name);
    stopNames.set(stop.sequence, name);
    const address = document.createElement("small");
    address.textContent = [stop.address, [stop.city, stop.state].filter(Boolean).join(", ")].filter(Boolean).join(" · ");
    first.appendChild(address); row.appendChild(first);
    const range = document.createElement("small");
    range.className = "stop-range";
    range.textContent = `Arrival range ${(Number(stop.arrival_fuel_gallons) * plan.vehicle.mpg).toFixed(1)} mi · Departure range ${(Number(stop.departure_fuel_gallons) * plan.vehicle.mpg).toFixed(1)} mi`;
    first.appendChild(range);
    const price = `$${Number(stop.price_usd_per_gallon).toFixed(3)}`;
    const values = [Number(stop.route_mile).toFixed(1), stop.price_estimated ? `${price} est.` : price,
      Number(stop.gallons_to_buy).toFixed(2), `$${stop.cost_usd}`];
    values.forEach((value, index) => {
      const cell = document.createElement("td");
      cell.setAttribute("role", "cell");
      const label = document.createElement("span");
      label.className = "mobile-stop-label";
      label.setAttribute("aria-hidden", "true");
      label.textContent = columnLabels[index];
      cell.append(label, value);
      row.appendChild(cell);
    });
    tbody.appendChild(row);
  }
  if (!plan.fuel_stops.length) {
    const row = document.createElement("tr"), cell = document.createElement("td");
    row.setAttribute("role", "row");
    cell.setAttribute("role", "cell");
    cell.colSpan = 5; cell.textContent = "Starting fuel covers this route. No purchase is needed.";
    row.appendChild(cell); tbody.appendChild(row);
  }
  const container = document.getElementById("map");
  function geometryOnly() {
    container.replaceChildren();
    container.dataset.mode = "geometry-only";
    const ns = "http://www.w3.org/2000/svg";
    const node = (tag, attrs, value) => {
      const e = document.createElementNS(ns, tag);
      for (const [key, v] of Object.entries(attrs)) e.setAttribute(key, v);
      if (value !== undefined) e.textContent = value;
      return e;
    };
    const points = plan.route.geometry.coordinates;
    const bounds = points.reduce((b, [x, y]) => [Math.min(b[0], x), Math.max(b[1], x), Math.min(b[2], y), Math.max(b[3], y)], [Infinity, -Infinity, Infinity, -Infinity]);
    const [minX, maxX, minY, maxY] = bounds;
    const dx = Math.max(maxX-minX, 0.01), dy = Math.max(maxY-minY, 0.01);
    const compact = container.clientWidth < 600;
    const width = compact ? 360 : 900, height = compact ? 300 : 420;
    const scale = Math.min((width - (compact ? 70 : 120))/dx, (compact ? 110 : 230)/dy);
    const project = (lon, lat) => [width/2+(lon-(minX+maxX)/2)*scale, height/2-(lat-(minY+maxY)/2)*scale];
    const svg = node("svg", {viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": "Route geometry and labeled fuel stops; no basemap"});
    svg.append(node("text", {x: compact ? 20 : 40, y: 35, class: "diagram-caption"}, synthetic ? "SYNTHETIC ROUTE GEOMETRY" : (compact ? "ROUTE GEOMETRY · NO BASEMAP" : "ROUTE GEOMETRY · BASEMAP UNAVAILABLE")));
    svg.append(node("polyline", {points: points.map(p => project(...p).join(",")).join(" "), fill: "none", stroke: "#24685f", "stroke-width": 5}));
    const mark = (lon, lat, label, detail, position) => {
      const [x,y] = project(lon,lat);
      svg.append(node("circle", {cx:x, cy:y, r:8, fill: "#e7ad4b", stroke:"#162c31", "stroke-width":2}));
      svg.append(node("text", {x,y:y+position, "text-anchor":"middle", class:"diagram-label"},label));
      if (detail) svg.append(node("text", {x,y:y+position+20, "text-anchor":"middle", class:"diagram-detail"},detail));
    };
    mark(plan.start.longitude, plan.start.latitude, "Start", "", -25);
    mark(plan.finish.longitude, plan.finish.latitude, "Finish", "", -25);
    for (const stop of plan.fuel_stops) mark(stop.longitude,stop.latitude, `Stop ${stop.sequence}`, stopDetail(stop), compact ? (stop.sequence % 2 ? 36 : 77) : 36);
    svg.append(node("text", {x:compact ? 20 : 40, y:height-20, class:"diagram-caption"}, compact ? "Geometry only · not a navigation map" : "Geometry only, not a navigation map. Costs and stops remain available offline."));
    container.appendChild(svg);
  }
  function popup(title, detail) {
    const box = document.createElement("div");
    const heading = document.createElement("div"); heading.className="popup-title"; heading.textContent=title;
    const content = document.createElement("div"); content.className="popup-detail"; content.textContent=detail;
    box.append(heading,content); return box;
  }
  function leafletMap() {
    if (!window.L) return;
    container.replaceChildren();
    const map = L.map(container, {scrollWheelZoom:false});
    container.dataset.mode="leaflet";
    L.tileLayer(tiles.url, {maxZoom:19, attribution:tiles.attribution}).addTo(map);
    const line = L.geoJSON(plan.route.geometry, {style:{className:"route-line",color:"#24685f",weight:5,opacity:.9}}).addTo(map);
    map.fitBounds(line.getBounds(), {padding:[32,32],maxZoom:13});
    for (const [label, point] of [["Start", plan.start], ["Finish", plan.finish]]) {
      L.circleMarker([point.latitude, point.longitude], {
        className: "route-endpoint", radius: 8, color: "#24685f",
        fillColor: label === "Start" ? "#24685f" : "#fff", fillOpacity: 1
      }).addTo(map).bindPopup(popup(label, point.label));
    }
    for (const stop of plan.fuel_stops) {
      const marker = L.circleMarker([stop.latitude, stop.longitude], {
        className: "route-fuel-stop", radius: 9, color: "#84510a", fillColor: "#e7ad4b", fillOpacity: 1
      }).addTo(map);
      marker.bindPopup(popup(`${stop.sequence}. ${stop.name}`, stopDetail(stop)));
      const name = stopNames.get(stop.sequence);
      const button = document.createElement("button");
      button.type = "button";
      button.className = "map-stop-link";
      button.textContent = name.textContent;
      button.setAttribute("aria-label", `${name.textContent}, show on map`);
      button.addEventListener("click", () => {
        map.setView(marker.getLatLng(), 13);
        marker.openPopup();
        container.scrollIntoView({block: "nearest"});
        container.focus({preventScroll: true});
      });
      name.replaceWith(button);
    }
  }
  // Always populate results first. A CDN outage must not hide the table or costs.
  geometryOnly();
  window.addEventListener("resize", () => { if (container.dataset.mode === "geometry-only") geometryOnly(); });
  if (!synthetic && tiles.url) {
    const stylesheet = document.createElement("link");
    stylesheet.rel = "stylesheet";
    stylesheet.href = "https://unpkg.com/leaflet@1.9.4/dist/leaflet.css";
    document.head.appendChild(stylesheet);
    if (window.L) leafletMap();
    else {
      const script=document.createElement("script");
      script.src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js";
      script.onload=leafletMap;
      document.head.appendChild(script);
    }
  }
})();
