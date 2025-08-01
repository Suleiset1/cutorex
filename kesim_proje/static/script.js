function addStockRow(length = '', quantity = '') {
    const table = document.getElementById('stockTable').getElementsByTagName('tbody')[0];
    const row = table.insertRow();
    row.innerHTML = `
        <td><input type="number" name="stock_length[]" class="form-control" value="${length}" required></td>
        <td><input type="number" name="stock_quantity[]" class="form-control" value="${quantity}" required></td>
        <td><button type="button" class="btn btn-danger btn-sm" onclick="this.closest('tr').remove()">Sil</button></td>
    `;
}
function addPartRow(length = '', quantity = '', label = '') {
    const table = document.getElementById('partTable').getElementsByTagName('tbody')[0];
    const row = table.insertRow();
    row.innerHTML = `
        <td><input type="number" name="part_length[]" class="form-control" value="${length}" required></td>
        <td><input type="number" name="part_quantity[]" class="form-control" value="${quantity}" required></td>
        <td><input type="text" name="part_label[]" class="form-control" value="${label}"></td>
        <td><button type="button" class="btn btn-danger btn-sm" onclick="this.closest('tr').remove()">Sil</button></td>
    `;
}
// Sayfa yüklendiğinde birer satır ekle
window.onload = function() {
    addStockRow();
    addPartRow();
    // Excel dosyası seçilirse required'ları kaldır
    document.getElementById('excelFile').addEventListener('change', function() {
        const stockInputs = document.querySelectorAll('input[name="stock_length[]"], input[name="stock_quantity[]"], input[name="part_length[]"], input[name="part_quantity[]"]');
        if (this.files.length > 0) {
            stockInputs.forEach(inp => inp.removeAttribute('required'));
        } else {
            stockInputs.forEach(inp => inp.setAttribute('required', 'required'));
        }
    });
}; 