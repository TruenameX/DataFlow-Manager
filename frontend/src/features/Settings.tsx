import { Backends } from "./execution/Backends";
import {
  scales,
  type InterfaceScale,
  usePreferences,
} from "../stores/workspace";
export function Settings() {
  const p = usePreferences();
  return (
    <section className="page settings">
      <div className="eyebrow">PREFERENCES / LOCAL</div>
      <h1>Настройки интерфейса</h1>
      <p className="muted">
        Сохраняются только безопасные настройки этого браузера.
      </p>
      <h2>Внешний вид</h2>
      <label>
        Тема
        <select
          aria-label="Тема"
          value={p.theme}
          onChange={(e) => p.set({ theme: e.target.value as typeof p.theme })}
        >
          <option value="system">Системная</option>
          <option value="light">Светлая</option>
          <option value="dark">Тёмная</option>
        </select>
      </label>
      <label>
        Масштаб интерфейса
        <select
          aria-label="Масштаб интерфейса"
          value={p.scale}
          onChange={(e) =>
            p.set({ scale: Number(e.target.value) as InterfaceScale })
          }
        >
          {scales.map((scale) => (
            <option key={scale} value={scale}>
              {scale}%
            </option>
          ))}
        </select>
      </label>
      <button
        className="scale-shortcut"
        aria-pressed={p.scale === 125}
        onClick={() => p.set({ scale: 125 })}
      >
        Установить 125%
      </button>
      <p className="muted small">
        Масштаб меняет текст и элементы. Плотность отдельно управляет отступами
        и высотой строк.
      </p>
      <label>
        Плотность
        <select
          aria-label="Плотность"
          value={p.density}
          onChange={(e) =>
            p.set({ density: e.target.value as typeof p.density })
          }
        >
          <option value="standard">Стандартная</option>
          <option value="compact">Компактная</option>
          <option value="comfortable">Комфортная</option>
        </select>
      </label>
      <button onClick={p.reset}>Восстановить настройки по умолчанию</button>
      <h2>Рабочее пространство</h2>
      <label>
        Ширина Explorer · {p.explorerWidth} ед. при 100%
        <input
          type="range"
          min="220"
          max="420"
          value={p.explorerWidth}
          onChange={(e) => p.set({ explorerWidth: Number(e.target.value) })}
        />
      </label>
      <label>
        Высота Output Panel · {p.outputHeight} ед. при 100%
        <input
          type="range"
          min="120"
          max="600"
          value={p.outputHeight}
          onChange={(e) => p.set({ outputHeight: Number(e.target.value) })}
        />
      </label>
      <label className="checkbox">
        <input
          type="checkbox"
          checked={p.expandedNav}
          onChange={(e) => p.set({ expandedNav: e.target.checked })}
        />
        Названия разделов меню
      </label>
      <label className="checkbox">
        <input
          type="checkbox"
          checked={p.explorer}
          onChange={(e) => p.set({ explorer: e.target.checked })}
        />
        Показывать Explorer
      </label>
      <label className="checkbox">
        <input
          type="checkbox"
          checked={p.output}
          onChange={(e) => p.set({ output: e.target.checked })}
        />
        Показывать результаты
      </label>
      <Backends />
      <h2>О приложении</h2>
      <p>DataFlow Manager 0.5.7-dev.0 · DataOps Console</p>
      <p className="muted">
        Доверенный локальный профиль. ETL работает локально.
      </p>
    </section>
  );
}
