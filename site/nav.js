// Overview page: highlight the nav link for the section in view. At the top of the page
// "Overview" stays highlighted; once a linked section reaches the header, its link takes over.
(function () {
  var links = Array.prototype.slice.call(document.querySelectorAll('.nav a[href^="#"]'));
  var overview = document.querySelector('.nav a[href="./"]');
  var sections = links
    .map(function (link) { return document.getElementById(link.getAttribute('href').slice(1)); })
    .filter(Boolean);
  if (!sections.length || !overview) return;

  function update() {
    var offset = document.querySelector('.app-header').offsetHeight + 24;
    var current = null;
    sections.forEach(function (section) {
      if (section.getBoundingClientRect().top - offset <= 0) current = section.id;
    });
    var atBottom = window.innerHeight + window.scrollY >= document.body.scrollHeight - 2;
    if (atBottom) current = sections[sections.length - 1].id;
    links.forEach(function (link) {
      if (link.getAttribute('href') === '#' + current) link.setAttribute('aria-current', 'location');
      else link.removeAttribute('aria-current');
    });
    if (current) overview.removeAttribute('aria-current');
    else overview.setAttribute('aria-current', 'page');
  }

  window.addEventListener('scroll', update, { passive: true });
  window.addEventListener('resize', update);
  window.addEventListener('hashchange', update);
  update();
})();
