/* RadCase — interactions de la démo : collage, réactions, plein écran. */
(() => {
  "use strict";

  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];

  /* --- Formulaire de cas : coller / glisser une image ------------------- */
  const form = $("[data-case-form]");
  if (form) {
    const input = $("#image-input", form);
    const preview = $("#image-preview", form);
    const zone = $("#dropzone", form);

    const showImage = (file) => {
      if (!file || !file.type || !file.type.startsWith("image/")) {
        return;
      }
      const imageFile = file.name
        ? file
        : new File([file], "collage.png", { type: file.type || "image/png" });
      try {
        const transfer = new DataTransfer();
        transfer.items.add(imageFile);
        input.files = transfer.files;
      } catch (_error) {
        window.alert("Ce navigateur ne permet pas de coller directement l'image. Choisissez un fichier.");
        return;
      }
      if (preview) {
        preview.src = URL.createObjectURL(imageFile);
        preview.hidden = false;
      }
    };

    form.addEventListener("paste", (event) => {
      const items = [...(event.clipboardData?.items || [])];
      const imageItem = items.find((item) => item.type.startsWith("image/"));
      if (!imageItem) {
        return; // collage de texte : comportement normal
      }
      event.preventDefault();
      showImage(imageItem.getAsFile());
    });

    if (input) {
      input.addEventListener("change", () => {
        if (input.files && input.files[0]) {
          showImage(input.files[0]);
        }
      });
    }

    if (zone) {
      ["dragenter", "dragover"].forEach((name) => {
        zone.addEventListener(name, (event) => {
          event.preventDefault();
          zone.classList.add("drag");
        });
      });
      ["dragleave", "drop"].forEach((name) => {
        zone.addEventListener(name, (event) => {
          event.preventDefault();
          zone.classList.remove("drag");
        });
      });
      zone.addEventListener("drop", (event) => {
        const file = event.dataTransfer?.files?.[0];
        if (file) {
          showImage(file);
        }
      });
    }
  }

  // Empêche le navigateur d'ouvrir une image déposée hors de la zone.
  window.addEventListener("dragover", (event) => event.preventDefault());
  window.addEventListener("drop", (event) => event.preventDefault());

  /* --- Réactions : mise à jour sans recharger la page ------------------- */
  document.addEventListener("submit", async (event) => {
    const reactionForm = event.target.closest("form.reaction-form");
    if (!reactionForm) {
      return;
    }
    event.preventDefault();
    const box = reactionForm.closest(".reactions");
    if (!box) {
      reactionForm.submit();
      return;
    }
    try {
      const response = await fetch(reactionForm.action, {
        method: "POST",
        body: new FormData(reactionForm),
        headers: { "X-Requested-With": "fetch" },
        credentials: "same-origin",
      });
      if (!response.ok || response.redirected) {
        window.location.reload();
        return;
      }
      box.outerHTML = await response.text();
    } catch (_error) {
      reactionForm.submit();
    }
  });

  // Referme le choix d'emoji quand on clique ailleurs.
  document.addEventListener("click", (event) => {
    $$("details.reaction-add[open]").forEach((details) => {
      if (!details.contains(event.target)) {
        details.removeAttribute("open");
      }
    });
  });

  /* --- Plein écran de l'image ------------------------------------------- */
  const dialog = $("#lightbox");
  if (dialog && typeof dialog.showModal === "function") {
    $$("[data-lightbox]").forEach((link) => {
      link.addEventListener("click", (event) => {
        event.preventDefault();
        const image = $("img", dialog);
        if (image) {
          image.src = link.getAttribute("href");
          dialog.showModal();
        }
      });
    });
    dialog.addEventListener("click", (event) => {
      if (event.target === dialog) {
        dialog.close();
      }
    });
    const close = $(".lightbox-close", dialog);
    if (close) {
      close.addEventListener("click", () => dialog.close());
    }
    dialog.addEventListener("close", () => {
      const image = $("img", dialog);
      if (image) {
        image.src = "";
      }
    });
  }

  /* --- Messages : disparition douce ------------------------------------- */
  window.setTimeout(() => {
    $$(".flash").forEach((flash) => flash.classList.add("out"));
  }, 4500);
})();
