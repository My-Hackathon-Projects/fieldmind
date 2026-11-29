const RAIL_KEY = "fieldmind.sidebar";
const RAIL = "rail";
const OPEN = "open";
// Matches the stylesheet's breakpoint between the phone drawer and the laptop sidebar.
const NARROW = "(max-width: 899px)";

// What the toggle shows and does: on a narrow screen it opens a drawer over the content, on a
// wide one it collapses the sidebar to a rail of icons, a choice kept between visits.
export function navView({ narrow, drawerOpen, stored }) {
  if (narrow) {
    return { drawer: drawerOpen, rail: false, expanded: drawerOpen,
      label: drawerOpen ? "Close the menu" : "Open the menu" };
  }
  const rail = stored === RAIL;
  return { drawer: false, rail, expanded: !rail,
    label: rail ? "Expand the menu" : "Collapse the menu" };
}

export function initNav({ toggle, tabs, scrim, content, storage = localStorage }) {
  const media = window.matchMedia(NARROW);
  let drawerOpen = false;

  function render() {
    const shown = navView({ narrow: media.matches, drawerOpen, stored: storage.getItem(RAIL_KEY) });
    document.body.classList.toggle("drawer-open", shown.drawer);
    document.body.classList.toggle("nav-rail", shown.rail);
    scrim.hidden = !shown.drawer;
    content.inert = shown.drawer;
    toggle.setAttribute("aria-expanded", String(shown.expanded));
    toggle.setAttribute("aria-label", shown.label);
  }

  function setDrawer(open, { focusToggle = false } = {}) {
    drawerOpen = open;
    render();
    if (open) tabs.querySelector('[aria-selected="true"]')?.focus();
    else if (focusToggle) toggle.focus();
  }

  toggle.addEventListener("click", () => {
    if (media.matches) {
      setDrawer(!drawerOpen);
      return;
    }
    storage.setItem(RAIL_KEY, storage.getItem(RAIL_KEY) === RAIL ? OPEN : RAIL);
    render();
  });
  scrim.addEventListener("click", () => setDrawer(false));
  tabs.addEventListener("click", (event) => {
    if (drawerOpen && event.target.closest('[role="tab"]')) setDrawer(false);
  });
  // While the drawer is open, Tab moves only between the toggle and the chosen section.
  document.addEventListener("keydown", (event) => {
    if (!drawerOpen) return;
    if (event.key === "Escape") {
      setDrawer(false, { focusToggle: true });
    } else if (event.key === "Tab") {
      const stops = [toggle, tabs.querySelector('[tabindex="0"]') ?? tabs.querySelector(
        '[role="tab"]')];
      const next = stops[(stops.indexOf(document.activeElement) + 1) % stops.length];
      event.preventDefault();
      next.focus();
    }
  });
  media.addEventListener("change", () => setDrawer(false));
  render();
}
