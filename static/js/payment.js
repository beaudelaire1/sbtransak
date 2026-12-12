// Page de paiement : formulaire de carte Stripe (Payment Element) intégré, à la charte du site.
// Fichier statique (CSP stricte) ; Stripe.js est chargé depuis js.stripe.com, jamais copié ici.
(() => {
  const form = document.getElementById("payment-form");
  if (!form || typeof window.Stripe !== "function") return;
  const button = document.getElementById("payment-submit");
  const message = document.getElementById("payment-message");
  const mount = document.getElementById("payment-element");
  const label = button.textContent;

  const showError = (text) => {
    message.textContent = text;
    message.classList.remove("hidden");
    message.focus?.();
  };

  // Palette noir et or du site (static/src/input.css, @theme).
  const appearance = {
    theme: "night",
    variables: {
      colorPrimary: "#d6a53a",
      colorBackground: "#17191d",
      colorText: "#f3f1ec",
      colorTextSecondary: "#9a9a9f",
      colorTextPlaceholder: "#6b6b70",
      colorDanger: "#e0574f",
      colorIcon: "#9a9a9f",
      fontFamily: 'Inter, "Segoe UI", system-ui, sans-serif',
      fontSizeBase: "16px",
      spacingUnit: "4px",
      borderRadius: "12px",
      focusBoxShadow: "0 0 0 2px #d6a53a",
      focusOutline: "none",
    },
    rules: {
      ".Input": { border: "1px solid rgba(255, 255, 255, 0.12)", boxShadow: "none", padding: "14px 16px" },
      ".Input:focus": { border: "1px solid #d6a53a" },
      ".Input--invalid": { border: "1px solid #e0574f" },
      ".Label": { fontWeight: "600", color: "#f3f1ec" },
      ".Tab": { border: "1px solid rgba(255, 255, 255, 0.12)", backgroundColor: "#0f1013" },
      ".Tab--selected": { borderColor: "#d6a53a", backgroundColor: "#17191d" },
    },
  };

  const stripe = window.Stripe(form.dataset.stripeKey, { locale: "fr" });
  const checkout = stripe.initCheckoutElementsSdk({
    clientSecret: form.dataset.clientSecret,
    elementsOptions: { appearance },
  });
  const paymentElement = checkout.createPaymentElement({ layout: "tabs" });
  paymentElement.on("ready", () => {
    mount.setAttribute("aria-busy", "false");
    mount.querySelector("[data-payment-loading]")?.remove();
  });
  paymentElement.mount("#payment-element");
  checkout.on("change", (session) => {
    button.disabled = !session.canConfirm;
  });
  const actionsReady = checkout.loadActions();

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    message.classList.add("hidden");
    button.disabled = true;
    button.textContent = "Paiement en cours…";
    const loaded = await actionsReady;
    if (loaded.type === "error") {
      showError(loaded.error.message || "Le paiement n'a pas pu démarrer. Rechargez la page.");
    } else {
      // En cas de succès, Stripe renvoie vers la page « merci » (return_url) : rien à faire ici.
      const result = await loaded.actions.confirm();
      if (result.type === "error") showError(result.error.message);
    }
    button.textContent = label;
    button.disabled = false;
  });
})();
