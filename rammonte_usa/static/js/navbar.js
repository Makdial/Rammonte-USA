/**
 * Navigation menus.
 *
 * The hamburger collapses the whole action bar on small screens, and each
 * grouped menu (Browse, Admin) opens its own dropdown. Both keep their
 * aria-expanded in sync and close on Escape or an outside click.
 */
(function () {
    "use strict";

    var MOBILE_BREAKPOINT = 768;

    /* --- Mobile hamburger ------------------------------------------------- */
    var toggle = document.getElementById("navToggle");
    var menu = document.getElementById("navMenu");

    function setMobileOpen(open) {
        if (!toggle || !menu) return;
        toggle.setAttribute("aria-expanded", open ? "true" : "false");
        menu.classList.toggle("open", open);
    }

    function isMobileOpen() {
        return !!toggle && toggle.getAttribute("aria-expanded") === "true";
    }

    if (toggle && menu) {
        toggle.addEventListener("click", function (event) {
            event.stopPropagation();
            setMobileOpen(!isMobileOpen());
        });

        window.addEventListener("resize", function () {
            if (window.innerWidth > MOBILE_BREAKPOINT && isMobileOpen()) {
                setMobileOpen(false);
            }
        });
    }

    /* --- Grouped dropdown menus ------------------------------------------- */
    var dropdowns = [];
    document.querySelectorAll("[data-dropdown]").forEach(function (item) {
        var button = item.querySelector(".nav-dropdown-toggle");
        var panel = item.querySelector(".nav-dropdown-menu");
        if (!button || !panel) return;
        dropdowns.push({item: item, button: button, panel: panel});
    });

    function setDropdown(entry, open) {
        entry.item.classList.toggle("open", open);
        entry.button.setAttribute("aria-expanded", open ? "true" : "false");
        entry.panel.hidden = !open;
    }

    function closeAllDropdowns(except) {
        dropdowns.forEach(function (entry) {
            if (entry !== except) setDropdown(entry, false);
        });
    }

    dropdowns.forEach(function (entry) {
        entry.button.addEventListener("click", function (event) {
            event.stopPropagation();
            var open = entry.button.getAttribute("aria-expanded") !== "true";
            closeAllDropdowns(entry);
            setDropdown(entry, open);
        });
        entry.button.addEventListener("keydown", function (event) {
            if (event.key !== "ArrowDown") return;
            event.preventDefault();
            setDropdown(entry, true);
            var first = entry.panel.querySelector(".nav-dropdown-item");
            if (first) first.focus();
        });
        entry.panel.addEventListener("keydown", function (event) {
            if (event.key !== "Escape") return;
            setDropdown(entry, false);
            entry.button.focus();
        });
    });

    // Close dropdowns (and the mobile panel) when tapping outside them.
    document.addEventListener("click", function (event) {
        dropdowns.forEach(function (entry) {
            if (!entry.item.contains(event.target)) setDropdown(entry, false);
        });
        if (!isMobileOpen()) return;
        if (menu && (menu.contains(event.target) || toggle.contains(event.target))) return;
        setMobileOpen(false);
    });

    // Close on Escape.
    document.addEventListener("keydown", function (event) {
        if (event.key !== "Escape") return;
        closeAllDropdowns(null);
        if (isMobileOpen()) {
            setMobileOpen(false);
            toggle.focus();
        }
    });
})();
