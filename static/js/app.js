// Comportements globaux. Compatible CSP stricte : aucun code inline, aucune évaluation.
// Les composants Alpine sont déclarés ici par Alpine.data() (build CSP d'Alpine).
document.documentElement.classList.remove("no-js");

// Apparition au défilement.
(() => {
  const items = document.querySelectorAll(".reveal");
  if (!("IntersectionObserver" in window)) {
    items.forEach((el) => el.classList.add("is-visible"));
    return;
  }
  const observer = new IntersectionObserver(
    (entries) => {
      entries.forEach((entry) => {
        if (entry.isIntersecting) {
          entry.target.classList.add("is-visible");
          observer.unobserve(entry.target);
        }
      });
    },
    { threshold: 0.12 },
  );
  items.forEach((el) => observer.observe(el));
})();

// Accessibilité : après un remplacement htmx, le focus va au premier message d'erreur
// ou au contenu chargé (ARCHITECTURE.md §6.6).
document.addEventListener("htmx:afterSettle", (event) => {
  // Avec hx-swap="outerHTML", la cible d'origine est détachée : on la retrouve par son id.
  const old = event.detail.target;
  const target = (old.id && document.getElementById(old.id)) || event.detail.elt || old;
  if (!target.isConnected) return;
  const focusable = target.querySelector('[role="alert"], [role="status"], .has-error input, .has-error textarea');
  const el = focusable || target;
  if (!el.hasAttribute("tabindex") && !/^(INPUT|TEXTAREA|SELECT|BUTTON|A)$/.test(el.tagName)) {
    el.setAttribute("tabindex", "-1");
  }
  el.focus({ preventScroll: false });
});

document.addEventListener("alpine:init", () => {
  // En-tête du site public : menu mobile et fond plein au défilement.
  window.Alpine.data("siteHeader", () => ({
    open: false,
    init() {
      if (this.$el.dataset.solid === "true") return;
      const update = () => this.$el.classList.toggle("is-solid", window.scrollY > 40);
      update();
      window.addEventListener("scroll", update, { passive: true });
    },
    toggle() {
      this.open = !this.open;
    },
    close() {
      this.open = false;
    },
    closeOnLink(event) {
      if (event.target.closest("a")) this.open = false;
    },
    get closed() {
      return !this.open;
    },
    get expanded() {
      return this.open ? "true" : "false";
    },
  }));

  // Carrousel de véhicules (accueil) : flèches, défilement automatique, pause.
  window.Alpine.data("carousel", () => ({
    paused: false,
    held: false,
    timer: null,
    init() {
      if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) this.paused = true;
      this.timer = setInterval(() => {
        if (!this.paused && !this.held && !document.hidden) this.step(1, true);
      }, 5000);
    },
    destroy() {
      clearInterval(this.timer);
    },
    step(direction, wrap) {
      const track = this.$refs.track;
      const slide = track.querySelector(".carousel-slide");
      if (!slide) return;
      const gap = parseFloat(getComputedStyle(track).columnGap) || 0;
      const width = slide.getBoundingClientRect().width + gap;
      const end = track.scrollWidth - track.clientWidth - 2;
      if (direction > 0 && track.scrollLeft >= end) {
        if (wrap) track.scrollTo({ left: 0, behavior: "smooth" });
        return;
      }
      track.scrollBy({ left: direction * width, behavior: "smooth" });
    },
    next() {
      this.step(1, true);
    },
    prev() {
      this.step(-1, false);
    },
    hold() {
      this.held = true;
    },
    release() {
      this.held = false;
    },
    toggle() {
      this.paused = !this.paused;
    },
    get pausedAttr() {
      return this.paused ? "true" : "false";
    },
    get toggleLabel() {
      return this.paused ? "Reprendre le défilement automatique" : "Mettre en pause le défilement automatique";
    },
    get toggleIcon() {
      return this.paused ? "▶" : "❚❚";
    },
  }));

  // Message éphémère.
  window.Alpine.data("flash", () => ({
    show: true,
    init() {
      setTimeout(() => this.hide(), 7000);
    },
    hide() {
      this.show = false;
    },
  }));

  // Coquille de la gestion : volet latéral (tiroir sur mobile), menu du compte.
  window.Alpine.data("gestionNav", () => ({
    open: false,
    init() {
      const title = document.title.split(" — ")[0];
      const crumb = this.$root.querySelector("[data-page-title]");
      if (crumb && title && title !== "Tableau de bord") crumb.textContent = title;
      else if (crumb) crumb.remove();
    },
    toggle() {
      this.open = !this.open;
      if (this.open) this.$nextTick(() => document.querySelector("#gestion-menu a")?.focus());
    },
    close() {
      this.open = false;
    },
    get shellClass() {
      return { "is-nav-open": this.open };
    },
    get expanded() {
      return this.open ? "true" : "false";
    },
  }));

  window.Alpine.data("userMenu", () => ({
    close() {
      this.$el.removeAttribute("open");
    },
  }));
});

// Vérification anti-robot Cloudflare Turnstile (rendu explicite, compatible CSP stricte).
// api.js appelle sbTurnstileReady une fois chargé ; htmx:load couvre les formulaires remplacés,
// dont le jeton, à usage unique, doit être redemandé.
(() => {
  const render = (root) => {
    if (!window.turnstile || !root || !root.querySelectorAll) return;
    const nodes = [...root.querySelectorAll("[data-turnstile-sitekey]")];
    if (root.matches && root.matches("[data-turnstile-sitekey]")) nodes.push(root);
    nodes.forEach((el) => {
      if (el.dataset.turnstileRendered) return;
      el.dataset.turnstileRendered = "1";
      window.turnstile.render(el, { sitekey: el.dataset.turnstileSitekey, language: "fr", theme: "dark" });
    });
  };
  window.sbTurnstileReady = () => render(document);
  document.addEventListener("htmx:load", (event) => render(event.detail.elt));
})();
