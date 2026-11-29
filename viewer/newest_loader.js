// Newest-answer-wins guard for anything that reloads from the server when a control changes:
// two quick changes send two requests, and the older, slower answer (or error) must not draw
// over the newer one. One loader per thing that is reloaded.
//   const loader = NewestLoader.create();
//   const isNewest = loader.begin();          // call before sending the request
//   try { data = await api(...); } catch (e) { if (!isNewest()) return; ... }
//   if (!isNewest()) return;                  // a newer request started meanwhile: drop this answer
(() => {
function create() {
  let latest = 0;
  return { begin() { const mine = ++latest; return () => mine === latest; } };
}

const api = { create };
if (typeof module !== "undefined") module.exports = api;
else window.NewestLoader = api;
})();
