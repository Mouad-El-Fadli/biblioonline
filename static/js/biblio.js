// Menu latéral rétractable sur mobile + fermeture automatique des alertes
document.addEventListener("DOMContentLoaded", () => {
  const sidebar = document.getElementById("sidebar");
  const toggle = document.getElementById("sidebar-toggle");
  const backdrop = document.getElementById("sidebar-backdrop");

  function setOpen(open) {
    if (!sidebar) return;
    sidebar.classList.toggle("open", open);
    backdrop.classList.toggle("show", open);
  }
  if (toggle) toggle.addEventListener("click", () => setOpen(!sidebar.classList.contains("open")));
  if (backdrop) backdrop.addEventListener("click", () => setOpen(false));

  setTimeout(() => {
    document.querySelectorAll(".alert-success, .alert-info").forEach((el) => {
      bootstrap.Alert.getOrCreateInstance(el).close();
    });
  }, 6000);
});
