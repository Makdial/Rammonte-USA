/* Client-side lists: watch queue, watch later, history (YouTube-style). */
(function () {
  const MAX = 100;
  const LISTS = { queue: "rammonte-queue", watchlater: "rammonte-watchlater", history: "rammonte-history" };

  function read(name) {
    try { return JSON.parse(localStorage.getItem(LISTS[name]) || "[]"); }
    catch (e) { return []; }
  }
  function write(name, list) {
    try { localStorage.setItem(LISTS[name], JSON.stringify(list.slice(0, MAX))); } catch (e) {}
    updateBadges();
    document.dispatchEvent(new CustomEvent("vlist:change", { detail: { name, list } }));
  }

  function makeList(name, opts) {
    opts = opts || {};
    return {
      name: name,
      list: function () { return read(name); },
      add: function (item) {
        if (!item || !item.id) return false;
        const list = read(name);
        if (opts.noDupes && list.some(x => String(x.id) === String(item.id))) return false;
        // For history, move to front if exists
        if (name === "history") {
          const filtered = list.filter(x => String(x.id) !== String(item.id));
          filtered.unshift(normalize(item));
          write(name, filtered);
          return true;
        }
        list.push(normalize(item));
        write(name, list);
        return true;
      },
      remove: function (id) { write(name, read(name).filter(x => String(x.id) !== String(id))); },
      clear: function () { write(name, []); },
      has: function (id) { return read(name).some(x => String(x.id) === String(id)); },
      nextAfter: function (id) {
        const list = read(name);
        const i = list.findIndex(x => String(x.id) === String(id));
        if (i < 0 || i + 1 >= list.length) return null;
        return list[i + 1];
      }
    };
  }

  function normalize(item) {
    return { id: item.id, title: item.title || "", url: item.url || "", thumb: item.thumb || "", duration: item.duration || "" };
  }

  window.VLists = { read, write, makeList };
  window.Queue = makeList("queue", { noDupes: true });
  window.WatchLater = makeList("watchlater", { noDupes: true });
  window.History = makeList("history");

  // backwards compat alias
  window.Queue.list = window.Queue.list || function () { return read("queue"); };

  function updateBadges() {
    const q = read("queue").length;
    document.querySelectorAll("[data-queue-badge]").forEach(el => { el.textContent = q; el.style.display = q ? "" : "none"; });
    const w = read("watchlater").length;
    document.querySelectorAll("[data-watchlater-badge]").forEach(el => { el.textContent = w; el.style.display = w ? "" : "none"; });
  }

  function escapeHtml(s) { return String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])); }

  function cardData(card) {
    const wrap = card.closest(".video-card-wrap") || card.parentElement;
    const titleEl = wrap.querySelector(".video-title");
    const thumbImg = wrap.querySelector(".video-thumbnail img");
    const durEl = wrap.querySelector(".video-duration");
    const href = card.getAttribute("href") || "";
    const m = href.match(/\/(\d+)(?:\/|$)/);
    const id = m ? m[1] : null;
    return { id, title: titleEl ? titleEl.textContent.trim() : "", url: href, thumb: thumbImg ? thumbImg.getAttribute("src") : "", duration: durEl ? durEl.textContent.trim() : "" };
  }

  function showToast(msg) {
    let t = document.getElementById("queue-toast");
    if (!t) { t = document.createElement("div"); t.id = "queue-toast"; t.className = "queue-toast"; document.body.appendChild(t); }
    t.textContent = msg;
    t.classList.add("show");
    clearTimeout(t._timer);
    t._timer = setTimeout(() => t.classList.remove("show"), 1600);
  }
  window.showToast = showToast;

  function injectCardButtons() {
    document.querySelectorAll(".video-card").forEach(card => {
      const wrap = card.closest(".video-card-wrap");
      if (!wrap || wrap.querySelector(".queue-add-btn")) return;
      const data = cardData(card);
      if (!data.id) return;
      // queue button (list with a plus; styled in videos.css)
      const qbtn = document.createElement("button");
      qbtn.type = "button";
      qbtn.className = "queue-add-btn";
      qbtn.title = "Add to queue";
      qbtn.setAttribute("aria-label", "Add to queue");
      qbtn.innerHTML = '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="9" y1="6" x2="20" y2="6"></line><line x1="9" y1="12" x2="20" y2="12"></line><line x1="9" y1="18" x2="15" y2="18"></line><line x1="3" y1="18" x2="7" y2="18"></line><line x1="5" y1="16" x2="5" y2="20"></line></svg>';
      qbtn.addEventListener("click", (e) => {
        e.preventDefault(); e.stopPropagation();
        const added = Queue.add(data);
        qbtn.classList.toggle("queued", Queue.has(data.id));
        showToast(added ? "Added to queue" : "Already in queue");
      });
      if (Queue.has(data.id)) qbtn.classList.add("queued");
      // watch later button (clock; styled in videos.css)
      const wbtn = document.createElement("button");
      wbtn.type = "button";
      wbtn.className = "wl-add-btn";
      wbtn.title = "Save to Watch later";
      wbtn.setAttribute("aria-label", "Save to Watch later");
      wbtn.innerHTML = '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"></circle><polyline points="12 6 12 12 16 14"></polyline></svg>';
      wbtn.addEventListener("click", (e) => {
        e.preventDefault(); e.stopPropagation();
        const added = WatchLater.add(data);
        wbtn.classList.toggle("saved", WatchLater.has(data.id));
        showToast(added ? "Saved to Watch later" : "Already saved");
      });
      if (WatchLater.has(data.id)) wbtn.classList.add("saved");
      const dl = wrap.querySelector(".card-download");
      if (dl && dl.parentNode) { dl.parentNode.insertBefore(qbtn, dl); dl.parentNode.insertBefore(wbtn, dl); }
      else {
        // No MP3 pill to anchor to (silent video): the buttons belong in the
        // thumbnail wrap, whose positioning context keeps them over the
        // picture instead of at the foot of the whole card.
        const thumbWrap = wrap.querySelector(".video-thumb-wrap") || wrap;
        thumbWrap.appendChild(qbtn); thumbWrap.appendChild(wbtn);
      }
    });
  }

  window.QueueUI = {
    render: function (container, listName) {
      listName = listName || "queue";
      if (!container) return;
      const L = listName === "queue" ? Queue : (listName === "watchlater" ? WatchLater : History);
      const list = L.list();
      container.innerHTML = "";
      const title = listName === "queue" ? "Queue is empty" : (listName === "watchlater" ? "Watch later is empty" : "History is empty");
      const hint = listName === "queue" ? "Add videos with the queue button on any video card." :
                   (listName === "watchlater" ? "Save videos with the clock button on any video card." : "Videos you watch appear here.");
      if (!list.length) {
        container.innerHTML = '<div class="empty-state"><span class="empty-icon">☰</span><h2>' + title + '</h2><p>' + hint + '</p></div>';
        addQueueExportButton(container, listName);
        return;
      }
      const play = document.createElement("a");
      play.className = "btn btn-primary";
      play.href = list[0].url;
      play.textContent = listName === "history" ? "Play first" : "Play all";
      play.style.marginRight = ".5rem";
      container.appendChild(play);

      const ul = document.createElement("div");
      ul.className = "queue-list draggable-list";
      list.forEach((item, idx) => {
        const row = document.createElement("div");
        row.className = "queue-item draggable-item";
        row.setAttribute("data-index", idx);
        row.setAttribute("data-id", item.id);
        row.innerHTML =
          '<span class="queue-index">' + (idx + 1) + '</span>' +
          (item.thumb ? '<img class="queue-thumb" src="' + item.thumb + '" alt="">' : '<span class="queue-thumb placeholder">▶</span>') +
          '<div class="queue-info"><a class="queue-title" href="' + item.url + '">' + escapeHtml(item.title) + '</a>' +
          (item.duration ? '<span class="queue-dur">' + item.duration + '</span>' : '') + '</div>' +
          '<button type="button" class="queue-remove" data-id="' + item.id + '" aria-label="Remove">✕</button>';
        ul.appendChild(row);
      });
      container.appendChild(ul);
      addQueueExportButton(container, listName);
      ul.querySelectorAll(".queue-remove").forEach(b => {
        b.addEventListener("click", () => { L.remove(b.dataset.id); window.QueueUI.render(container, listName); });
      });
      const clear = document.createElement("button");
      clear.type = "button"; clear.className = "btn btn-outline";
      clear.textContent = listName === "history" ? "Clear history" : "Clear";
      clear.style.marginTop = "1rem";
      clear.addEventListener("click", () => { L.clear(); window.QueueUI.render(container, listName); });
      container.appendChild(clear);
      // Drag-and-drop reordering (queue/watch-later only; history stays chronological)
      if (listName !== "history") initDragAndDrop(container, listName);
    }
  };

  // Drag-and-drop reordering for queue lists. Rows carry their video id, so
  // the saved order is read back from the DOM order after a drop.
  function initDragAndDrop(container, listName) {
    const items = container.querySelectorAll(".draggable-item");
    if (items.length <= 1) return;

    items.forEach(item => {
      item.setAttribute("draggable", "true");
      item.addEventListener("dragstart", function () {
        setTimeout(() => this.classList.add("dragging"), 0);
      });
      item.addEventListener("dragend", function () {
        const wasDragging = this.classList.contains("dragging");
        this.classList.remove("dragging");
        if (wasDragging) reorderQueue(container, listName);
      });
    });

    // The container element itself survives re-renders, so bind once per
    // container instead of stacking a listener on every render.
    if (container.dataset.dragBound) return;
    container.dataset.dragBound = "1";
    container.addEventListener("dragover", function (e) {
      const listEl = container.querySelector(".draggable-list");
      const draggable = container.querySelector(".draggable-item.dragging");
      if (!listEl || !draggable) return;
      e.preventDefault();
      const afterElement = getDragAfterElement(listEl, e.clientY);
      if (!afterElement) listEl.appendChild(draggable);
      else listEl.insertBefore(draggable, afterElement);
    });
  }

  function getDragAfterElement(listEl, y) {
    const draggableElements = [...listEl.querySelectorAll(".draggable-item:not(.dragging)")];
    return draggableElements.reduce((closest, child) => {
      const box = child.getBoundingClientRect();
      const offset = y - box.top - box.height / 2;
      if (offset < 0 && offset > closest.offset) {
        return { offset: offset, element: child };
      }
      return closest;
    }, { offset: Number.NEGATIVE_INFINITY }).element;
  }

  function reorderQueue(container, listName) {
    const byId = {};
    read(listName).forEach(item => { byId[String(item.id)] = item; });
    const newOrder = [];
    container.querySelectorAll(".draggable-item").forEach(row => {
      const item = byId[String(row.getAttribute("data-id"))];
      if (item) newOrder.push(item);
    });
    if (newOrder.length) write(listName, newOrder);
    window.QueueUI.render(container, listName);
  }

  // Export the current list as JSON. The button is appended inside the
  // container, so re-rendering clears it instead of piling up copies.
  function addQueueExportButton(container, listName) {
    const exportBtn = document.createElement("button");
    exportBtn.type = "button";
    exportBtn.className = "btn btn-outline queue-export-btn";
    exportBtn.textContent = "Export Queue";
    exportBtn.style.marginTop = "1rem";
    exportBtn.style.marginLeft = ".5rem";
    exportBtn.addEventListener("click", () => {
      const text = JSON.stringify(read(listName), null, 2);
      const blob = new Blob([text], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = listName + "-backup.json";
      a.click();
      URL.revokeObjectURL(url);
    });
    container.appendChild(exportBtn);
  }

  window.QueueAutoAdvance = function (currentId) {
    const next = Queue.nextAfter(currentId);
    if (!next || !next.url) return;
    Queue.remove(currentId);
    window.location.href = next.url;
  };

  // Record a view in history when on a detail page
  window.recordHistory = function (item) {
    if (!item || !item.id) return;
    History.add(item);
  };

  document.addEventListener("DOMContentLoaded", () => {
    injectCardButtons();
    updateBadges();
  });
  // re-render on changes
  document.addEventListener("vlist:change", () => updateBadges());
})();
