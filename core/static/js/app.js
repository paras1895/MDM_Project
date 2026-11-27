/* PayGuard minimal frontend behaviour. */

document.addEventListener("DOMContentLoaded", function () {
  // Sidebar toggle on small screens.
  var toggle = document.getElementById("sidebar-toggle");
  var sidebar = document.getElementById("sidebar");
  if (toggle && sidebar) {
    toggle.addEventListener("click", function () {
      sidebar.classList.toggle("open");
    });
    document.addEventListener("click", function (event) {
      if (
        window.innerWidth <= 860 &&
        sidebar.classList.contains("open") &&
        !sidebar.contains(event.target) &&
        !toggle.contains(event.target)
      ) {
        sidebar.classList.remove("open");
      }
    });
  }

  // Investigation form: show only the fields relevant to the selected action.
  var action = document.getElementById("id_action");
  function updateInvestigationFields() {
    if (!action) return;
    var value = action.value;
    var groups = {
      note: document.getElementById("notes-group"),
      assign: document.getElementById("assignee-group"),
      status: document.getElementById("status-group"),
      decision: document.getElementById("decision-group"),
    };
    if (groups.note) groups.note.style.display = value === "note" ? "" : "none";
    if (groups.assign) groups.assign.style.display = value === "assign" ? "" : "none";
    if (groups.status) groups.status.style.display = value === "status" ? "" : "none";
    if (groups.decision) groups.decision.style.display = value === "status" ? "" : "none";
  }
  if (action) {
    action.addEventListener("change", updateInvestigationFields);
    updateInvestigationFields();
  }
});
