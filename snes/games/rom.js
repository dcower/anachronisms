import { initThemeToggle } from '../../shared/theme.js';
initThemeToggle();

const image = document.querySelector('#capture');
const still = document.querySelector('#still');
const toggle = document.querySelector('#motion');
const reduced = matchMedia('(prefers-reduced-motion: reduce)');
function pause() {
  still.getContext('2d').drawImage(image, 0, 0);
  still.hidden = false;
  image.hidden = true;
  toggle.textContent = 'Play GIF';
}
function play() {
  image.hidden = false;
  still.hidden = true;
  toggle.textContent = 'Pause GIF';
}
function ready() {
  if (reduced.matches) pause();
  toggle.hidden = false;
}
if (image.complete && image.naturalWidth) ready();
else image.addEventListener('load', ready, {once:true});
toggle.addEventListener('click', () => image.hidden ? play() : pause());
reduced.addEventListener('change', () => { if (reduced.matches && !image.hidden && image.naturalWidth) pause(); });
