/* Product detail: gallery switching + live price calculator.
   The pricing algorithm mirrors pricing_service (Phase 5):
   full months -> full weeks -> remaining days, each at its own rate. */
(function () {
  "use strict";

  /* ---------------- Gallery ---------------- */
  var main = document.getElementById("galleryMain");
  if (main) {
    document.querySelectorAll(".thumb").forEach(function (btn) {
      btn.addEventListener("click", function () {
        main.src = btn.dataset.src;
        document.querySelectorAll(".thumb").forEach(function (t) {
          t.classList.remove("active");
        });
        btn.classList.add("active");
      });
    });
  }

  /* ---------------- Price calculator ---------------- */
  var card = document.querySelector(".price-card");
  if (!card) return;

  var daily = parseFloat(card.dataset.daily) || 0;
  var weekly = parseFloat(card.dataset.weekly) || 0;
  var monthly = parseFloat(card.dataset.monthly) || 0;
  var deposit = parseFloat(card.dataset.deposit) || 0;
  var minDays = parseInt(card.dataset.min, 10) || 1;
  var maxDays = parseInt(card.dataset.max, 10) || 90;

  var startEl = document.getElementById("rentStart");
  var endEl = document.getElementById("rentEnd");
  var errEl = document.getElementById("calcError");
  var hintEl = document.getElementById("calcHint");
  var breakdownEl = document.getElementById("calcBreakdown");
  var rowsEl = document.getElementById("calcRows");

  var money = function (n) {
    return n.toLocaleString("en-IN", {
      style: "currency",
      currency: "INR",
      minimumFractionDigits: 0,
      maximumFractionDigits: 0,
    });
  };

  var DAY_MS = 86400000;

  /* ---------------- Booking CTA ----------------
     Hidden form fields only ever carry VALID dates; the server
     re-computes and re-validates everything on the quote page. */
  var bookBtn = document.getElementById("bookBtn");
  var bookStart = document.getElementById("bookStart");
  var bookEnd = document.getElementById("bookEnd");
  var isOwner = !!bookBtn && bookBtn.textContent.indexOf("your listing") !== -1;

  function syncBooking(valid) {
    if (!bookBtn || isOwner) return;
    bookBtn.disabled = !valid;
    if (valid) {
      bookStart.value = startEl.value;
      bookEnd.value = endEl.value;
    }
  }

  function setError(msg) {
    errEl.textContent = msg;
    errEl.hidden = !msg;
    breakdownEl.hidden = !!msg;
    hintEl.hidden = !!msg || breakdownEl.hidden === false;
  }

  function calculate() {
    if (!startEl.value || !endEl.value) {
      setError("");
      hintEl.hidden = false;
      syncBooking(false);
      return;
    }

    var start = new Date(startEl.value + "T00:00:00");
    var end = new Date(endEl.value + "T00:00:00");
    var days = Math.round((end - start) / DAY_MS) + 1; // inclusive

    if (days < 1) {
      setError("The end date must be on or after the start date.");
      syncBooking(false);
      return;
    }
    if (days < minDays) {
      setError("Minimum rental is " + minDays + " day" + (minDays > 1 ? "s" : "") + ".");
      syncBooking(false);
      return;
    }
    if (days > maxDays) {
      setError("Maximum rental is " + maxDays + " days.");
      syncBooking(false);
      return;
    }

    // Split: full months -> full weeks -> remaining days
    var months = monthly > 0 ? Math.floor(days / 30) : 0;
    var rest = days - months * 30;
    var weeks = weekly > 0 ? Math.floor(rest / 7) : 0;
    var remDays = rest - weeks * 7;

    var rows = [];
    var rental = 0;
    if (months) { var m = months * monthly; rental += m;
      rows.push([months + " month" + (months > 1 ? "s" : "") + " × " + money(monthly), money(m)]); }
    if (weeks) { var w = weeks * weekly; rental += w;
      rows.push([weeks + " week" + (weeks > 1 ? "s" : "") + " × " + money(weekly), money(w)]); }
    if (remDays) { var d = remDays * daily; rental += d;
      rows.push([remDays + " day" + (remDays > 1 ? "s" : "") + " × " + money(daily), money(d)]); }

    rowsEl.innerHTML = rows
      .map(function (r) {
        return '<div class="calc-row"><span>' + r[0] + "</span><span>" + r[1] + "</span></div>";
      })
      .join("");

    document.getElementById("calcRental").textContent = money(rental);
    document.getElementById("calcDeposit").textContent = money(deposit);
    document.getElementById("calcGrand").textContent = money(rental + deposit);

    setError("");
    hintEl.hidden = true;
    breakdownEl.hidden = false;
    syncBooking(true);
  }

  // Can't pick dates in the past; end follows start
  var today = new Date();
  var iso = function (dt) {
    return dt.toISOString().slice(0, 10);
  };
  startEl.min = iso(today);
  endEl.min = iso(today);

  /* ---------------- Booking CTA ----------------
     Hidden fields only ever carry VALID dates; the server re-computes
     and re-validates everything on the quote page. */

  startEl.addEventListener("change", function () {
    endEl.min = startEl.value || iso(today);
    if (endEl.value && endEl.value < startEl.value) endEl.value = startEl.value;
    calculate();
  });
  endEl.addEventListener("change", calculate);
})();
