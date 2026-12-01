const copyStatus = document.getElementById('copy-status');
let clearStatus;

for (const button of document.querySelectorAll('[data-copy-target]')) {
  const command = document.getElementById(button.dataset.copyTarget);
  const label = button.querySelector('span');
  button.hidden = false;

  let resetLabel;
  button.addEventListener('click', async () => {
    clearTimeout(resetLabel);
    clearTimeout(clearStatus);
    copyStatus.textContent = '';

    try {
      await navigator.clipboard.writeText(command.textContent);
      label.textContent = 'Copied';
      copyStatus.textContent = 'Command copied.';
    } catch {
      const selection = document.getSelection();
      if (selection) {
        const range = document.createRange();
        range.selectNodeContents(command);
        selection.removeAllRanges();
        selection.addRange(range);
      }
      label.textContent = 'Copy';
      copyStatus.textContent = selection
        ? 'Command selected. Use your copy shortcut.'
        : 'Select and copy the command manually.';
    }

    resetLabel = setTimeout(() => { label.textContent = 'Copy'; }, 2600);
    clearStatus = setTimeout(() => { copyStatus.textContent = ''; }, 7000);
  });
}
