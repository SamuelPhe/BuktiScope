const form = document.querySelector('#analyze-form');
const fileInput = document.querySelector('#receipt-file');
const dropzone = document.querySelector('#dropzone');
const filePreview = document.querySelector('#file-preview');
const fileName = document.querySelector('#file-name');
const fileSize = document.querySelector('#file-size');
const errorBox = document.querySelector('#upload-error');
const submitButton = document.querySelector('#submit-button');
const buttonLabel = document.querySelector('.button-label');
const results = document.querySelector('#results');
let selectedFile = null;

function formatBytes(bytes) {
  return bytes < 1024 * 1024 ? (bytes / 1024).toFixed(1) + ' KB' : (bytes / 1024 / 1024).toFixed(2) + ' MB';
}
function formatRupiah(value) {
  return new Intl.NumberFormat('id-ID', { style: 'currency', currency: 'IDR', maximumFractionDigits: 0 }).format(value);
}
function setFile(file) {
  errorBox.classList.add('hidden');
  if (!file) return;
  if (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type)) return showError('Pilih gambar JPG, PNG, atau WEBP.');
  if (file.size > 10 * 1024 * 1024) return showError('Ukuran file maksimum 10 MB.');
  selectedFile = file;
  fileName.textContent = file.name;
  fileSize.textContent = formatBytes(file.size);
  filePreview.classList.remove('hidden');
  dropzone.classList.add('hidden');
}
function removeFile() {
  selectedFile = null;
  fileInput.value = '';
  filePreview.classList.add('hidden');
  dropzone.classList.remove('hidden');
}
function showError(message) {
  errorBox.textContent = message;
  errorBox.classList.remove('hidden');
}
function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, function (character) {
    return ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[character];
  });
}
fileInput.addEventListener('change', () => setFile(fileInput.files[0]));
document.querySelector('#remove-file').addEventListener('click', removeFile);
['dragenter', 'dragover'].forEach(name => dropzone.addEventListener(name, event => {
  event.preventDefault();
  dropzone.classList.add('dragover');
}));
['dragleave', 'drop'].forEach(name => dropzone.addEventListener(name, event => {
  event.preventDefault();
  dropzone.classList.remove('dragover');
}));
dropzone.addEventListener('drop', event => setFile(event.dataTransfer.files[0]));

form.addEventListener('submit', async event => {
  event.preventDefault();
  errorBox.classList.add('hidden');
  if (!selectedFile) return showError('Pilih gambar bukti transfer terlebih dahulu.');
  const amountInput = document.querySelector('#expected-amount').value.trim();
  const amountDigits = amountInput.replace(/[^0-9]/g, '');
  const recipient = document.querySelector('#expected-recipient').value.trim();
  const headers = {
    'Content-Type': selectedFile.type,
    'X-File-Name': encodeURIComponent(selectedFile.name)
  };
  if (amountDigits) headers['X-Expected-Amount'] = amountDigits;
  if (recipient) headers['X-Expected-Recipient'] = encodeURIComponent(recipient);

  submitButton.disabled = true;
  buttonLabel.textContent = 'Sedang menganalisis…';
  try {
    const response = await fetch('/api/analyze', { method: 'POST', headers, body: selectedFile });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.detail || 'Pemeriksaan gagal.');
    renderResult(payload);
    results.classList.remove('hidden');
    results.scrollIntoView({ behavior: 'smooth', block: 'start' });
  } catch (error) {
    showError(error.message || 'Terjadi kesalahan saat menganalisis gambar.');
  } finally {
    submitButton.disabled = false;
    buttonLabel.textContent = 'Analisis bukti transfer';
  }
});

function renderAmountConsistency(consistency) {
  const box = document.querySelector('#amount-consistency-box');
  const title = document.querySelector('#amount-consistency-title');
  const values = document.querySelector('#amount-consistency-values');
  const note = document.querySelector('#amount-consistency-note');

  if (!consistency) {
    box.classList.add('hidden');
    return;
  }

  const roleLabels = {
    transfer_labeled: 'nominal transfer',
    fee_labeled: 'biaya/admin',
    debit_total_labeled: 'total debit'
  };
  const formatRoles = roles => roles.map(role => roleLabels[role] || role).join(', ');

  box.dataset.status = consistency.status || 'insufficient_data';
  box.classList.remove('hidden');
  values.textContent = '';

  if (consistency.checked) {
    const formula = formatRupiah(consistency.transfer_amount_idr) + ' + ' +
      formatRupiah(consistency.fee_amount_idr) + ' = ' +
      formatRupiah(consistency.calculated_debit_total_idr);
    values.textContent = formula + ' · Total debit terbaca: ' +
      formatRupiah(consistency.detected_debit_total_idr);

    if (consistency.status === 'consistent') {
      title.textContent = 'Perhitungan nominal sesuai';
      note.textContent = 'Nominal transfer + biaya sama dengan total debit. Ini hanya pemeriksaan angka dari gambar, bukan verifikasi transaksi.';
    } else {
      title.textContent = 'Perhitungan nominal berbeda';
      note.textContent = 'Selisih total debit terhadap hasil penjumlahan: ' +
        formatRupiah(Math.abs(consistency.difference_idr)) +
        '. Periksa OCR, label, dan mutasi rekening secara manual.';
    }
    return;
  }

  if (consistency.status === 'ocr_unavailable') {
    title.textContent = 'OCR belum tersedia';
    note.textContent = 'Pasang Tesseract OCR agar label dan nominal dapat dibaca.';
  } else if (consistency.status === 'ambiguous') {
    title.textContent = 'Kandidat nominal lebih dari satu';
    note.textContent = 'Tidak dihitung otomatis karena ada beberapa kandidat untuk: ' +
      formatRoles(consistency.ambiguous_roles || []) + '.';
  } else if (consistency.status === 'insufficient_confidence') {
    title.textContent = 'Confidence OCR belum cukup';
    note.textContent = 'Pemeriksaan aritmetika memerlukan confidence OCR minimal 40.';
  } else {
    title.textContent = 'Belum cukup label untuk dihitung';
    note.textContent = 'Belum ditemukan satu kandidat yang jelas untuk: ' +
      formatRoles(consistency.missing_roles || []) + '.';
  }
}

function renderResult(data) {
  const overview = document.querySelector('#result-overview');
  const parsedScore = Number(data.risk_score);
  const riskScore = Number.isFinite(parsedScore) ? Math.min(100, Math.max(0, parsedScore)) : 0;
  const degrees = Math.round(riskScore * 3.6);
  overview.innerHTML = '<div class="score-ring" style="--score:' + degrees + 'deg"><div class="score-ring-inner">' + escapeHtml(riskScore) + '</div></div>' +
    '<div class="overview-copy"><span class="status-chip ' + escapeHtml(data.status) + '">' + escapeHtml(data.status_label) + '</span>' +
    '<h3>Skor risiko gambar: ' + escapeHtml(riskScore) + '/100</h3><p>Skor adalah ringkasan sinyal pemeriksaan, bukan probabilitas penipuan.</p></div>';
  document.querySelector('#findings-list').innerHTML = data.findings.map(item =>
    '<div class="finding"><span class="finding-dot ' + escapeHtml(item.severity) + '"></span><div><b>' +
    escapeHtml(item.title) + '</b><p>' + escapeHtml(item.detail) + '</p></div><span class="points">' +
    (item.points ? '+' + escapeHtml(item.points) + ' poin' : 'Info') + '</span></div>'
  ).join('');
  document.querySelector('#finding-count').textContent = data.findings.length + ' temuan';
  document.querySelector('#ocr-language').textContent = data.ocr.available ? 'OCR ' + data.ocr.language : 'OCR nonaktif';
  document.querySelector('#ocr-content').textContent = data.ocr.text || (data.ocr.available ? 'Belum ada teks yang berhasil dibaca.' : 'OCR tidak aktif. Instal Tesseract untuk menyalakan pembacaan teks.');
  document.querySelector('#detected-amounts').textContent = data.ocr.amounts_idr.length ? data.ocr.amounts_idr.map(formatRupiah).join(' · ') : 'Tidak terbaca';
  renderAmountConsistency(data.ocr.amount_consistency);
  const ocrAnnotation = document.querySelector('#ocr-annotation');
  const ocrOverlay = data.ocr.overlay_data_url;
  const safeOcrOverlay = typeof ocrOverlay === 'string' &&
    /^data:image\\/jpeg;base64,[A-Za-z0-9+/]+={0,2}$/.test(ocrOverlay)
    ? ocrOverlay
    : null;
  if (safeOcrOverlay) {
    document.querySelector('#ocr-overlay-image').src = safeOcrOverlay;
    const amountRoleLabels = {
      transfer_labeled: 'Label: nominal transfer',
      amount_labeled: 'Label: nominal umum',
      fee_labeled: 'Label: biaya/admin',
      debit_total_labeled: 'Label: total debit',
      balance_labeled: 'Label: saldo',
      unclassified: 'Label belum dikenali'
    };
    document.querySelector('#ocr-region-list').innerHTML = (data.ocr.amount_regions || []).map((region, index) => {
      const roleLabel = amountRoleLabels[region.amount_role] || 'Label belum dikenali';
      const contextPosition = region.context_position === 'adjacent_label_above'
        ? ' · label di atas nominal'
        : region.context_position === 'same_line' ? ' · label sebaris' : '';
      const context = region.context_label ? ' (' + region.context_label + ')' : '';
      return '<div><span>' + (index + 1) + '</span><b>' + escapeHtml(formatRupiah(region.amount_idr)) +
        '</b><small>' + escapeHtml(roleLabel + context + contextPosition) + ' · X ' + escapeHtml(region.x) + ' · Y ' + escapeHtml(region.y) +
        ' · ' + escapeHtml(region.width) + ' × ' + escapeHtml(region.height) + ' px</small></div>';
    }).join('');
    ocrAnnotation.classList.remove('hidden');
  } else {
    document.querySelector('#ocr-overlay-image').removeAttribute('src');
    document.querySelector('#ocr-region-list').textContent = '';
    ocrAnnotation.classList.add('hidden');
  }
  const props = [
    ['Nama file', data.image.filename], ['Format aktual', data.image.format],
    ['Dimensi', data.image.width + ' × ' + data.image.height + ' px'], ['Ukuran', formatBytes(data.image.size_bytes)],
    ['Metadata', data.image.metadata.metadata_present ? data.image.metadata.exif_fields_count + ' field EXIF' : 'Tidak ditemukan'],
    ['SHA-256', data.image.sha256.slice(0, 18) + '…']
  ];
  if (data.image.similar_in_session) {
    props.push([
      'Kemiripan dalam sesi',
      'Jarak ' + data.image.similar_in_session.hamming_distance + ' bit · ' +
      data.image.similar_in_session.previous_sha256_prefix + '…'
    ]);
  }
  document.querySelector('#file-properties').innerHTML = props.map(([label, value]) =>
    '<div class="property"><span>' + escapeHtml(label) + '</span><b>' + escapeHtml(String(value)) + '</b></div>'
  ).join('');
  const ela = document.querySelector('#ela-content');
  const previewDataUrl = data.ela?.preview_data_url;
  const safePreviewDataUrl = typeof previewDataUrl === 'string' &&
    /^data:image\/png;base64,[A-Za-z0-9+/]+={0,2}$/.test(previewDataUrl)
    ? previewDataUrl
    : null;
  if (data.ela && data.ela.available && safePreviewDataUrl) {
    const hotspots = Array.isArray(data.ela.hotspots) ? data.ela.hotspots : [];
    const hotspotMarkup = hotspots.length
      ? '<div class="hotspot-list"><b>Area dengan perbedaan relatif tertinggi</b>' +
        hotspots.map((region, index) =>
          '<div><span>' + (index + 1) + '</span><small>X ' + escapeHtml(region.x) + ' · Y ' + escapeHtml(region.y) +
          ' · ' + escapeHtml(region.width) + ' × ' + escapeHtml(region.height) + ' px</small><em>mean ' +
          escapeHtml(region.mean_difference) + '</em></div>'
        ).join('') + '</div>'
      : '<p class="muted-copy">Tidak ditemukan tile dengan perbedaan relatif yang melewati ambang tampilan. Ini bukan bukti bahwa gambar tidak diedit.</p>';
    ela.innerHTML = '<img src="' + safePreviewDataUrl + '" alt="Peta ELA dengan kotak area perbedaan relatif">' +
      hotspotMarkup +
      '<p class="muted-copy">Rata-rata perbedaan ' + escapeHtml(data.ela.mean_difference) + '; persentil 95 ' +
      escapeHtml(data.ela.p95_difference) + '. ' + escapeHtml(data.ela.interpretation) + '</p>';
  } else if (data.ela && data.ela.available) {
    ela.textContent = 'Pratinjau ELA tidak tersedia dalam format gambar yang diizinkan.';
  } else {
    ela.innerHTML = '<p class="muted-copy">ELA hanya ditampilkan untuk JPEG. Ini bukan berarti file PNG/WEBP aman atau mencurigakan.</p>';
  }
  document.querySelector('#disclaimer-text').textContent = data.disclaimer;
}
document.querySelector('#new-analysis').addEventListener('click', () => {
  results.classList.add('hidden');
  removeFile();
  form.reset();
  document.querySelector('#analyzer').scrollIntoView({ behavior: 'smooth', block: 'start' });
});