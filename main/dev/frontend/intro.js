(() => {
  if (matchMedia("(prefers-reduced-motion: reduce)").matches || !Element.prototype.animate) return;

  const side = document.querySelector(".side");
  const brand = side.querySelector(".brand");
  const identity = brand.querySelector(".brand-identity");
  const panel = side.getClientRects().length ? side : brand;
  const panelRect = panel.getBoundingClientRect();
  const logoRect = identity.getBoundingClientRect();

  const screen = document.createElement("div");
  screen.className = "intro-screen";
  screen.setAttribute("aria-hidden", "true");
  const logo = identity.cloneNode(true);
  logo.style.left = `${logoRect.left}px`;
  logo.style.top = `${logoRect.top}px`;
  screen.append(logo);
  document.body.append(screen);

  const { width, height } = screen.getBoundingClientRect();
  const scale = Math.min(1.65, (width - 32) / logoRect.width);
  const x = (width - logoRect.width) / 2 - logoRect.left;
  const y = (height - logoRect.height) / 2 - logoRect.top;
  const centered = `translate(${x}px, ${y}px) scale(${scale})`;
  const right = Math.max(0, width - panelRect.right);
  const bottom = Math.max(0, height - panelRect.bottom);
  const radius = getComputedStyle(panel).borderRadius;
  const panelClip = `inset(${panelRect.top}px ${right}px ${bottom}px ${panelRect.left}px round ${radius})`;
  const fullClip = "inset(0px 0px 0px 0px round 0px)";
  const backgroundColor = getComputedStyle(side).backgroundColor;
  const duration = 800;
  const ease = "cubic-bezier(.35, 0, .2, 1)";

  logo.animate([
    { opacity: 0, transform: `${centered} scale(.88)` },
    { opacity: 1, transform: centered, offset: .22 },
    { opacity: 1, transform: centered, offset: .28, easing: ease },
    { opacity: 1, transform: "none", offset: .9 },
    { opacity: 1, transform: "none" },
  ], { duration, fill: "both" });

  const transition = screen.animate([
    { clipPath: fullClip, backgroundColor: "#000", opacity: 1 },
    { clipPath: fullClip, backgroundColor: "#000", opacity: 1, offset: .28, easing: ease },
    { clipPath: panelClip, backgroundColor, opacity: 1, offset: .9 },
    { clipPath: panelClip, backgroundColor, opacity: 0 },
  ], { duration, fill: "both" });
  transition.onfinish = () => screen.remove();
})();
