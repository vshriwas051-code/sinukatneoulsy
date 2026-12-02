// MediTrack - small vanilla JS helpers
(function () {
  "use strict";

  // Animate progress bars from 0 to their width once the page has painted.
  requestAnimationFrame(function () {
    requestAnimationFrame(function () {
      document.body.classList.add("bars-ready");
    });
  });

  // Live clock in the header.
  var clock = document.getElementById("clock");
  if (clock) {
    var tick = function () {
      var now = new Date();
      var date = now.toLocaleDateString("en-GB", {
        weekday: "short", day: "2-digit", month: "short", year: "numeric"
      });
      var time = now.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
      clock.textContent = date + "  ·  " + time;
    };
    tick();
    setInterval(tick, 1000);
  }

  // Confirm dialogs for dangerous forms: <form data-confirm="...">
  document.querySelectorAll("form[data-confirm]").forEach(function (form) {
    form.addEventListener("submit", function (e) {
      if (!window.confirm(form.getAttribute("data-confirm"))) {
        e.preventDefault();
      }
    });
  });

  // Toast flash messages: close button + auto-hide after 4 seconds.
  document.querySelectorAll(".flash").forEach(function (flash, i) {
    var dismiss = function () {
      if (flash.classList.contains("hide")) return;
      flash.classList.add("hide");
      setTimeout(function () { flash.remove(); }, 320);
    };
    var btn = flash.querySelector(".flash-close");
    if (btn) btn.addEventListener("click", dismiss);
    setTimeout(dismiss, 4000 + i * 300);
  });

  // Clickable table rows: <tr class="row-link" data-href="...">
  document.querySelectorAll("tr.row-link[data-href]").forEach(function (row) {
    row.addEventListener("click", function (e) {
      if (e.target.closest("a, button")) return;
      window.location.href = row.getAttribute("data-href");
    });
  });

  // Intake review: when staff change the department, pre-select the least busy
  // doctor of that department (lowest load, then lowest id - same rule as logic.py).
  var dept = document.getElementById("dept_id");
  var doctor = document.getElementById("doctor_id");
  if (dept && doctor) {
    dept.addEventListener("change", function () {
      var best = null;
      doctor.querySelectorAll("option[data-dept]").forEach(function (opt) {
        if (opt.getAttribute("data-dept") !== dept.value) return;
        var load = parseInt(opt.getAttribute("data-load"), 10);
        var id = parseInt(opt.value, 10);
        if (!best || load < best.load || (load === best.load && id < best.id)) {
          best = { opt: opt, load: load, id: id };
        }
      });
      if (best) best.opt.selected = true;
    });
  }

  // SQL console: clickable examples fill the box and run; Ctrl/Cmd+Enter runs.
  var form = document.getElementById("console-form");
  var box = document.getElementById("sql");
  if (form && box) {
    document.querySelectorAll(".example[data-sql]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        box.value = btn.getAttribute("data-sql");
        form.submit();
      });
    });
    box.addEventListener("keydown", function (e) {
      if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
        e.preventDefault();
        form.submit();
      }
    });
  }
})();
