const clientPicker = document.getElementById('mcp-client');
const clientSetups = document.querySelectorAll('[data-client]');

function showClientSetup() {
  for (const setup of clientSetups) {
    setup.hidden = setup.dataset.client !== clientPicker.value;
  }
}

showClientSetup();
clientPicker.closest('.client-picker').hidden = false;
clientPicker.addEventListener('change', showClientSetup);
window.addEventListener('pageshow', showClientSetup);

const copyStatus = document.getElementById('copy-status');
let clearStatus;

for (const button of document.querySelectorAll('[data-copy-target]')) {
  const source = document.getElementById(button.dataset.copyTarget);
  const label = button.querySelector('span');
  button.hidden = false;

  let resetLabel;
  button.addEventListener('click', async () => {
    clearTimeout(resetLabel);
    clearTimeout(clearStatus);
    copyStatus.textContent = '';

    try {
      await navigator.clipboard.writeText(source.textContent);
      label.textContent = 'Copied';
      copyStatus.textContent = 'Copied to clipboard.';
    } catch {
      const selection = document.getSelection();
      if (selection) {
        const range = document.createRange();
        range.selectNodeContents(source);
        selection.removeAllRanges();
        selection.addRange(range);
      }
      label.textContent = selection ? 'Selected' : 'Copy';
      copyStatus.textContent = selection
        ? 'Text selected. Use your copy shortcut.'
        : 'Select and copy the text manually.';
    }

    resetLabel = setTimeout(() => { label.textContent = 'Copy'; }, 2600);
    clearStatus = setTimeout(() => { copyStatus.textContent = ''; }, 7000);
  });
}
