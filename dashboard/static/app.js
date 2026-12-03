'use strict';
const theme = document.getElementById('theme');
const saved = localStorage.getItem('bridge-theme');
if (saved === 'dark' || saved === 'light') document.documentElement.dataset.theme = saved;
if (theme) theme.addEventListener('click', () => {
  const next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
  document.documentElement.dataset.theme = next;
  localStorage.setItem('bridge-theme', next);
});
document.querySelectorAll('input[name="selected"]').forEach(input => input.addEventListener('change', () => {
  if (document.querySelectorAll('input[name="selected"]:checked').length > 5) {
    input.checked = false;
    alert('Select up to five mailboxes.');
  }
}));
