import { initVersionLabel } from './about.mjs';

initVersionLabel();
const main = document.querySelector('#main');
const heading = document.createElement('h2');
heading.textContent = 'Brewery production forecasting';
const status = document.createElement('p');
status.textContent = 'Initial setup: sales synchronization and inventory management are not yet available.';
main.append(heading, status);
document.body.dataset.ready = 'true';
