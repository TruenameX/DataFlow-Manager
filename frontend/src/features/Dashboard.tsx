import {
  Database,
  PlugZap,
  Plus,
  ArrowRight,
  Activity,
  ShieldCheck,
} from "lucide-react";
import { useSources } from "../api/queries";
import { useSession } from "../stores/workspace";
import { ErrorBox } from "../components/ui";
export function Dashboard({
  catalog,
  create,
}: {
  catalog: () => void;
  create: () => void;
}) {
  const query = useSources();
  const operations = useSession((s) => s.operations);
  const checks = useSession((s) => s.checks);
  const values = Object.values(checks);
  return (
    <section className="page dashboard">
      <div className="page-heading">
        <div>
          <div className="eyebrow">DATAOPS CONSOLE / OVERVIEW</div>
          <h1>Обзор рабочей среды</h1>
          <p className="muted">
            Источники данных и результаты вашей текущей сессии
          </p>
        </div>
        <span className="local-chip">
          <ShieldCheck size={14} />
          Локальная среда
        </span>
      </div>
      {query.isError && (
        <ErrorBox error={query.error} retry={() => void query.refetch()} />
      )}
      <div className="metrics">
        <div>
          <Database size={20} />
          <span>Зарегистрировано источников</span>
          <strong>{query.data?.length ?? "—"}</strong>
          <small>Конфигурации PostgreSQL</small>
        </div>
        <div>
          <PlugZap size={20} />
          <span>Сохранено результатов проверок</span>
          <strong>{values.filter((v) => v.code !== "running").length}</strong>
          <small>Последний результат каждого источника</small>
        </div>
        <div>
          <Activity size={20} />
          <span>Ошибок в операциях</span>
          <strong>{operations.filter((o) => o.kind === "error").length}</strong>
          <small>В текущей сессии браузера</small>
        </div>
      </div>
      <div className="section-heading">
        <h2>Быстрые действия</h2>
      </div>
      <div className="quick-actions">
        <button onClick={create}>
          <Plus size={20} />
          <div>
            <strong>Добавить источник</strong>
            <span>Сохранить параметры PostgreSQL</span>
          </div>
        </button>
        <button onClick={catalog}>
          <Database size={20} />
          <div>
            <strong>Открыть каталог</strong>
            <span>Управление конфигурациями</span>
          </div>
          <ArrowRight size={16} />
        </button>
      </div>
      <div className="section-heading">
        <h2>Последние операции</h2>
        <span className="muted small">Только текущая сессия</span>
      </div>
      {operations.length ? (
        <ul className="recent-operations">
          {operations.slice(0, 8).map((o) => (
            <li key={o.id}>
              <span className={`event-mark ${o.kind}`} />
              <span>{o.text}</span>
              <time>{new Date(o.at).toLocaleTimeString("ru")}</time>
            </li>
          ))}
        </ul>
      ) : (
        <div className="quiet-empty">
          <Activity size={22} />
          <p>Операций пока нет</p>
          <span>Сохранение конфигураций и явные проверки появятся здесь.</span>
        </div>
      )}
      <div className="security-note">
        <ShieldCheck size={18} />
        <span>
          Connection Check отражает результат одного запроса. Фоновые проверки и
          постоянный мониторинг не выполняются.
        </span>
      </div>
    </section>
  );
}
