// The Hamiltonian Jungle — main.js
// KaTeX auto-render initialisation + minor UI helpers
//
// Both KaTeX and auto-render are defer'd and listed before this script,
// so renderMathInElement is available by the time this executes.

renderMathInElement(document.body, {
  delimiters: [
    { left: "$$",  right: "$$",  display: true  },
    { left: "$",   right: "$",   display: false },
    { left: "\\[", right: "\\]", display: true  },
    { left: "\\(", right: "\\)", display: false }
  ],
  throwOnError: false,
  errorColor: "#cc0000",
  trust: false,
  strict: false
});

document.addEventListener("DOMContentLoaded", function () {
  // Mark the active nav link based on current page filename
  var page = window.location.pathname.split("/").pop() || "index.html";
  document.querySelectorAll(".nav-links a").forEach(function (a) {
    if (a.getAttribute("href") === page) a.classList.add("active");
  });

  // ── Mobile hamburger ──────────────────────────────────────────────────────
  var nav      = document.querySelector(".site-nav");
  var navInner = document.querySelector(".nav-inner");
  if (!nav || !navInner) return;

  // Inject the toggle button
  var menuBtn = document.createElement("button");
  menuBtn.className = "nav-menu-btn";
  menuBtn.setAttribute("aria-label", "Open menu");
  menuBtn.setAttribute("aria-expanded", "false");
  menuBtn.textContent = "☰";
  navInner.appendChild(menuBtn);

  function closeMenu() {
    nav.classList.remove("nav-open");
    menuBtn.setAttribute("aria-expanded", "false");
    menuBtn.textContent = "☰";
  }

  menuBtn.addEventListener("click", function (e) {
    e.stopPropagation();
    var open = nav.classList.toggle("nav-open");
    menuBtn.setAttribute("aria-expanded", open ? "true" : "false");
    menuBtn.textContent = open ? "✕" : "☰";
  });

  // Close when clicking outside the nav
  document.addEventListener("click", function (e) {
    if (!nav.contains(e.target)) closeMenu();
  });

  // Mobile: tap "Models" to toggle its sub-menu instead of relying on :hover
  document.querySelectorAll(".nav-dropdown > button").forEach(function (btn) {
    btn.addEventListener("click", function (e) {
      if (window.innerWidth <= 680) {
        e.stopPropagation();
        btn.parentElement.classList.toggle("open");
      }
    });
  });
});
