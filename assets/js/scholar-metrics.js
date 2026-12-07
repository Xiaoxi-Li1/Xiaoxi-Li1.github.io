(function () {
  'use strict';

  var script = document.currentScript;
  if (!script || typeof window.fetch !== 'function') return;

  var sources = [script.dataset.localSource, script.dataset.cdnSource, script.dataset.rawSource].filter(Boolean);
  var author = script.dataset.scholarAuthor;
  var timestamps = new WeakMap();
  var lastAttempt = 0;
  var inFlight = false;
  var refreshInterval = 5 * 60 * 1000;
  var maximumAge = 24 * 60 * 60 * 1000;

  function parseTime(value) {
    if (typeof value !== 'string') return NaN;
    var normalized = value.trim().replace(' ', 'T').replace(/(\.\d{3})\d+/, '$1');
    if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?$/.test(normalized)) return NaN;
    if (!/(?:Z|[+-]\d{2}:\d{2})$/.test(normalized)) normalized += 'Z';
    return Date.parse(normalized);
  }

  var snapshotTime = parseTime(script.dataset.updated) || 0;

  function validCount(value) {
    return Number.isSafeInteger(value) && value >= 0;
  }

  function canUpdate(element, time) {
    return time >= (timestamps.get(element) || snapshotTime);
  }

  function apply(data) {
    if (!data || data.scholar_id !== author) return false;
    var time = parseTime(data.updated);
    if (!Number.isFinite(time) || time > Date.now() + refreshInterval) return false;

    var complete = !!data.publications && typeof data.publications === 'object' && !Array.isArray(data.publications);
    document.querySelectorAll('[data-profile-metric]').forEach(function (metric) {
      var value = data[metric.dataset.profileMetric];
      var target = metric.querySelector('[data-profile-value]');
      // A failed GitHub request must not replace an established total with zero.
      if (!target || !validCount(value) || (value === 0 && parseFloat(target.textContent) > 0)) {
        complete = false;
        return;
      }
      if (!canUpdate(metric, time)) {
        complete = false;
        return;
      }
      var label = String(value);
      if (metric.hasAttribute('data-compact-count') && value >= 1000) {
        var tenths = Math.floor(value / 100) + (value % 100 >= 50 ? 1 : 0);
        label = (tenths / 10).toFixed(1) + 'k';
      }
      target.textContent = label;
      timestamps.set(metric, time);
    });

    var total = document.getElementById('total_cit');
    if (total && validCount(data.citedby) && canUpdate(total, time) && !(data.citedby === 0 && parseFloat(total.textContent) > 0)) {
      total.textContent = data.citedby;
      timestamps.set(total, time);
    }
    document.querySelectorAll('[data-scholar-id], .show_paper_citations').forEach(function (element) {
      var id = element.dataset.scholarId || element.getAttribute('data');
      var paper = (data.publications || {})[id];
      if (!paper || !validCount(paper.num_citations) || !canUpdate(element, time)) return;
      element.textContent = element.dataset.scholarId ? paper.num_citations : '| Citations: ' + paper.num_citations;
      timestamps.set(element, time);
      var metric = element.closest('[data-citation-metric]');
      if (!metric) return;
      var threshold = Number(metric.dataset.citationThreshold);
      metric.hidden = paper.num_citations <= (Number.isFinite(threshold) ? threshold : 0);
      var emphasis = Number(metric.dataset.emphasisThreshold);
      metric.classList.toggle('publication__metric--emphasized', paper.num_citations >= (Number.isFinite(emphasis) ? emphasis : 100));
    });
    return complete && Date.now() - time <= maximumAge;
  }

  function request(url) {
    var controller = typeof AbortController === 'function' ? new AbortController() : null;
    return new Promise(function (resolve, reject) {
      var timer = setTimeout(function () {
        if (controller) controller.abort();
        reject(new Error('Statistics request timed out'));
      }, 4000);
      var options = { cache: 'no-store', credentials: 'omit' };
      if (controller) options.signal = controller.signal;
      fetch(url, options).then(function (response) {
        if (!response.ok) throw new Error('Statistics unavailable');
        return response.json();
      }).then(function (data) {
        clearTimeout(timer);
        resolve(data);
      }, function (error) {
        clearTimeout(timer);
        reject(error);
      });
    });
  }

  function refresh(force) {
    if (inFlight || (!force && Date.now() - lastAttempt < refreshInterval)) return;
    inFlight = true;
    lastAttempt = Date.now();
    function next(index) {
      if (index >= sources.length) return Promise.resolve();
      return request(sources[index]).then(function (data) {
        return apply(data) ? undefined : next(index + 1);
      }, function () { return next(index + 1); });
    }
    next(0).then(function () { inFlight = false; }, function () { inFlight = false; });
  }

  refresh(true);
  window.addEventListener('pageshow', function (event) {
    if (event.persisted) refresh(false);
  });
  document.addEventListener('visibilitychange', function () {
    if (document.visibilityState === 'visible') refresh(false);
  });
})();
