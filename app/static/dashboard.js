// Draws the dashboard charts from the JSON embedded in the page (#dashboard-data).
// Kept out of the HTML so the Content-Security-Policy can forbid inline scripts.
window.addEventListener("DOMContentLoaded", () => {
  if (!window.Chart) return;  // offline / CDN blocked: KPIs and tables still work
  const d = JSON.parse(document.getElementById("dashboard-data").textContent);
  const css = getComputedStyle(document.documentElement);
  const color = (name, fallback) => (css.getPropertyValue(name).trim() || fallback);
  const primary = color("--primary", "#2563eb"), ok = color("--ok", "#15803d"),
        warn = color("--warn", "#b45309"), danger = color("--danger", "#b91c1c"), muted = color("--muted", "#6b7280");
  Chart.defaults.color = muted;
  Chart.defaults.maintainAspectRatio = false;
  const pounds = v => (v / 100).toLocaleString(undefined, {maximumFractionDigits: 0});
  const label = s => s.replace(/_/g, " ").replace(/^./, c => c.toUpperCase());

  new Chart(document.getElementById("chart-rent"), {
    type: "bar",
    data: {
      labels: d.monthly_rent.map(r => r.month),
      datasets: [
        {label: "Charged", data: d.monthly_rent.map(r => r.charged_minor / 100), backgroundColor: primary},
        {label: "Collected", data: d.monthly_rent.map(r => r.collected_minor / 100), backgroundColor: ok},
      ],
    },
    options: {scales: {y: {beginAtZero: true, ticks: {callback: v => v.toLocaleString()}}}},
  });

  new Chart(document.getElementById("chart-aging"), {
    type: "bar",
    data: {
      labels: Object.keys(d.arrears_aging),
      datasets: [{label: "Owed", data: Object.values(d.arrears_aging).map(v => v / 100),
                  backgroundColor: [warn, warn, danger, danger]}],
    },
    options: {indexAxis: "y", plugins: {legend: {display: false}}},
  });

  const statusOrder = ["open", "assigned", "in_progress", "on_hold", "resolved", "closed", "cancelled"];
  const statuses = statusOrder.filter(s => d.maintenance.by_status[s]);
  new Chart(document.getElementById("chart-status"), {
    type: "doughnut",
    data: {labels: statuses.map(label),
           datasets: [{data: statuses.map(s => d.maintenance.by_status[s]),
                       backgroundColor: [danger, warn, primary, muted, ok, "#64748b", "#cbd5e1"]}]},
  });

  const cats = Object.keys(d.maintenance.by_category);
  new Chart(document.getElementById("chart-category"), {
    type: "bar",
    data: {labels: cats.map(label), datasets: [{label: "Requests", data: cats.map(c => d.maintenance.by_category[c]),
                                                backgroundColor: primary}]},
    options: {plugins: {legend: {display: false}}, scales: {y: {beginAtZero: true, ticks: {precision: 0}}}},
  });
});
