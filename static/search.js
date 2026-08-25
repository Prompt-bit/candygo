(() => {
  const overview = document.querySelector(".overview-text");
  if (
    overview &&
    !window.matchMedia("(prefers-reduced-motion: reduce)").matches
  ) {
    const text = overview.textContent;
    overview.textContent = "";
    overview.classList.add("is-typing");

    let index = 0;
    const timer = window.setInterval(() => {
      overview.textContent += text[index];
      index += 1;
      if (index >= text.length) {
        window.clearInterval(timer);
        overview.classList.remove("is-typing");
      }
    }, 1);
  }

  const input = document.getElementById("search");
  const box = document.getElementById("suggestions");
  if (!input || !box) return;

  let activeIndex = -1;
  let current = [];
  let aborter = null;

  const hide = () => {
    activeIndex = -1;
    current = [];
    box.innerHTML = "";
    box.style.display = "none";
  };

  const show = () => {
    box.style.display = current.length ? "block" : "none";
  };

  const render = () => {
    box.innerHTML = "";
    current.forEach((s, idx) => {
      const el = document.createElement("div");
      el.className = "suggest-item" + (idx === activeIndex ? " active" : "");
      el.textContent = s;
      el.setAttribute("role", "option");
      el.onmousedown = (e) => {
        e.preventDefault();
        input.value = s;
        hide();
        input.form?.submit();
      };
      box.appendChild(el);
    });
    show();
  };

  const fetchSuggestions = async (q) => {
    if (aborter) aborter.abort();
    aborter = new AbortController();

    const res = await fetch(`/suggest?q=${encodeURIComponent(q)}`, {
      signal: aborter.signal,
      headers: { Accept: "application/json" },
    });
    if (!res.ok) return [];
    const data = await res.json();
    return Array.isArray(data.suggestions) ? data.suggestions : [];
  };

  input.addEventListener("input", async () => {
    const q = input.value.trim();
    if (q.length < 2) return hide();

    try {
      current = await fetchSuggestions(q);
      activeIndex = -1;
      render();
    } catch {
      // ignored
    }
  });

  input.addEventListener("keydown", (e) => {
    if (!current.length) return;

    if (e.key === "ArrowDown") {
      e.preventDefault();
      activeIndex = Math.min(activeIndex + 1, current.length - 1);
      render();
      return;
    }

    if (e.key === "ArrowUp") {
      e.preventDefault();
      activeIndex = Math.max(activeIndex - 1, 0);
      render();
      return;
    }

    if (e.key === "Escape") {
      hide();
      return;
    }

    if (e.key === "Enter" && activeIndex >= 0) {
      e.preventDefault();
      input.value = current[activeIndex];
      hide();
      input.form?.submit();
    }
  });

  document.addEventListener("click", (e) => {
    if (e.target === input || box.contains(e.target)) return;
    hide();
  });
})();
