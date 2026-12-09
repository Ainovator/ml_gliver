/* Manual predictions are separate from completed-product statistics. */
let calculatorReady = false;
function prepareCalculator() {
  if (calculatorReady || !state.calculator) return;
  const families = state.calculator.families;
  $('predict-family').innerHTML = families.map(f => `<option value="${esc(f)}">${esc(f)}</option>`).join('');
  const celesta = families.find(f => f === 'селеста');
  if (celesta) $('predict-family').value = celesta;
  $('predict-submit').disabled = false;
  calculatorReady = true;
}
document.addEventListener('fabric-state', prepareCalculator);
prepareCalculator();
function calculatorInput() {
  return Object.fromEntries(new FormData($('predict-form')));
}
$('predict-form').addEventListener('input', () => {
  $('predict-result').hidden = true;
  $('predict-message').hidden = true;
});
$('predict-form').addEventListener('submit', async event => {
  event.preventDefault();
  const button = $('predict-submit'), data = calculatorInput();
  button.disabled = true;
  button.textContent = 'Рассчитываем…';
  $('predict-result').hidden = true;
  $('predict-message').hidden = true;
  try {
    const result = await post('/api/predict', data);
    // Never label a response with parameters edited while the request ran.
    if (JSON.stringify(calculatorInput()) !== JSON.stringify(data)) return;
    const cards = result.predictions.map(p => `<article class="prediction-card ${p.name === 'CatBoost' ? 'experimental' : ''}"><h3>${esc(p.name)}</h3><strong>${fmt(p.value, 2)}</strong><span class="unit">пог. м</span><p>${p.name === 'Ridge' ? 'Модель текущей статистики' : 'Экспериментальная модель бустинга'}</p></article>`).join('');
    const warnings = result.warnings.length ? `<div class="prediction-warnings"><b>Для этих параметров прогноз менее надёжен</b><ul>${result.warnings.map(w => `<li>${esc(w)}</li>`).join('')}</ul></div>` : '';
    $('predict-result').innerHTML = `<div class="prediction-cards">${cards}</div><p class="prediction-context">${esc(data.width)} × ${esc(data.depth)} × ${esc(data.height)} мм · ${esc(data.comfort)} · ${esc(data.family)}<br>Разница моделей: ${fmt(result.difference, 3)} пог. м. Это расхождение прогнозов, а не оценка ошибки: норматив для этого расчёта не задан.</p>${warnings}`;
    $('predict-result').hidden = false;
  } catch (error) {
    $('predict-message').textContent = error.message;
    $('predict-message').hidden = false;
  } finally {
    button.disabled = false;
    button.textContent = 'Рассчитать расход';
  }
});
