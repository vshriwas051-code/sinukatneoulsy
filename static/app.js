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
      clock.textContent = date + "  " + time;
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

  // Flash messages: close button, and success messages fade out after a while.
  document.querySelectorAll(".flash").forEach(function (flash) {
    var dismiss = function () {
      flash.classList.add("hide");
      setTimeout(function () { flash.remove(); }, 300);
    };
    var btn = flash.querySelector(".flash-close");
    if (btn) btn.addEventListener("click", dismiss);
    if (flash.classList.contains("flash-success")) setTimeout(dismiss, 6000);
  });
})();
