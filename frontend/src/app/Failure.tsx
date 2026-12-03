export function ApplicationFailure() {
  return (
    <main className="page">
      <h1>Не удалось открыть рабочую область</h1>
      <p>
        Перезагрузите приложение или вернитесь к каталогу. Несохранённые
        изменения могут быть потеряны.
      </p>
      <div className="actions">
        <button onClick={() => window.location.reload()}>Перезагрузить</button>
        <a href="/pipelines">Каталог потоков</a>
        <a href="/">Обзор</a>
      </div>
    </main>
  );
}
