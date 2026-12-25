// Se ejecuta antes de pintar para evitar un destello del tema equivocado.
const theme = localStorage.getItem("px-theme");
if (theme) document.documentElement.dataset.theme = theme;
