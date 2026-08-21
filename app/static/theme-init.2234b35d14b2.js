try {
  document.documentElement.dataset.theme = localStorage.getItem('learnflow_theme') || 'dark';
} catch (_) {
  document.documentElement.dataset.theme = 'dark';
}
