import { useEffect, useState, useRef } from "react";
import { useForm } from "react-hook-form";
import { api, ApiError, type Source, type SourceInput } from "../api/client";
import { queryClient, refreshSources } from "../api/queries";
import { useSession } from "../stores/workspace";
import { ErrorBox } from "../components/ui";
const labels: Record<keyof SourceInput, string> = {
  name: "Название",
  host: "Host",
  port: "Port",
  database: "Database",
  username: "Username",
  password: "Пароль",
};
const keys = ["name", "host", "port", "database", "username"] as const;
export function SourceForm({
  source,
  onSaved,
  onCancel,
}: {
  source?: Source;
  onSaved: (s: Source) => void;
  onCancel: () => void;
}) {
  const mounted = useRef(false);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  const [baseline] = useState(source);
  const saving = useRef(false);
  const tab = source?.id ?? "new";
  const [changePassword, setChangePassword] = useState(false);
  const [failure, setFailure] = useState<unknown>();
  const {
    register,
    handleSubmit,
    reset,
    resetField,
    setError,
    formState: { errors, isDirty, isSubmitting },
  } = useForm<SourceInput>({
    defaultValues: source
      ? {
          name: source.name,
          host: source.host,
          port: source.port,
          database: source.database,
          username: source.username,
          password: "",
        }
      : {
          name: "",
          host: "",
          port: 5432,
          database: "",
          username: "",
          password: "",
        },
    shouldUnregister: true,
  });
  const mark = useSession((s) => s.mark);
  useEffect(() => {
    mark(tab, isDirty);
    return () => mark(tab, false);
  }, [isDirty, mark, tab]);
  useEffect(
    () => () => {
      resetField("password");
    },
    [resetField],
  );
  const save = handleSubmit(async (values) => {
    if (saving.current) return;
    saving.current = true;
    setFailure(undefined);
    try {
      let result: Source;
      if (source) {
        const patch: Partial<SourceInput> = {};
        for (const key of keys)
          if (values[key] !== baseline?.[key])
            Object.assign(patch, { [key]: values[key] });
        if (changePassword) patch.password = values.password;
        if (!Object.keys(patch).length) {
          resetField("password");
          if (mounted.current) onSaved(source);
          return;
        }
        result = await api.patch(source.id, patch);
      } else result = await api.create(values);
      if (mounted.current) {
        resetField("password");
        reset({
          name: result.name,
          host: result.host,
          port: result.port,
          database: result.database,
          username: result.username,
          password: "",
        });
        mark(tab, false);
      }
      queryClient.setQueryData(["source", result.id], result);
      await refreshSources();
      useSession
        .getState()
        .log(
          "success",
          source
            ? "Конфигурация источника обновлена"
            : "Источник создан. Проверку подключения можно запустить явно.",
        );
      if (mounted.current) onSaved(result);
    } catch (error) {
      if (!mounted.current) {
        useSession
          .getState()
          .log("error", "Сохранение конфигурации не выполнено");
        return;
      }
      resetField("password");
      if (error instanceof ApiError) {
        for (const field of error.fields)
          setError(field as keyof SourceInput, {
            message: "Проверьте значение",
          });
        if (error.code === "source_name_conflict")
          setError("name", { message: "Имя уже занято" });
      }
      setFailure(error);
    } finally {
      saving.current = false;
    }
  });
  return (
    <section className="page form-page">
      <div className="eyebrow">POSTGRESQL / КОНФИГУРАЦИЯ</div>
      <h1>{source ? "Редактирование источника" : "Новый источник"}</h1>
      <p className="muted">
        Параметры сохраняются в DataFlow Manager. Подключение проверяется
        отдельной командой.
      </p>
      <form id="source-form" onSubmit={save} autoComplete="off">
        <div className="form-grid">
          {keys.map((key) => (
            <label key={key}>
              {labels[key]}
              <input
                {...register(key, {
                  required: "Обязательное поле",
                  ...(key === "port"
                    ? {
                        valueAsNumber: true,
                        min: { value: 1, message: "От 1 до 65535" },
                        max: { value: 65535, message: "От 1 до 65535" },
                      }
                    : {
                        maxLength: {
                          value:
                            key === "name" ? 255 : key === "host" ? 253 : 63,
                          message: "Слишком длинное значение",
                        },
                      }),
                })}
                aria-label={labels[key]}
                type={key === "port" ? "number" : "text"}
                aria-invalid={!!errors[key]}
                autoCapitalize="none"
                spellCheck={false}
              />
              {errors[key] && (
                <span className="field-error">{errors[key]?.message}</span>
              )}
            </label>
          ))}
        </div>
        {source && (
          <label className="checkbox">
            <input
              type="checkbox"
              checked={changePassword}
              onChange={(e) => {
                setChangePassword(e.target.checked);
                resetField("password");
              }}
            />
            Изменить пароль
          </label>
        )}
        {(!source || changePassword) && (
          <label className="password-field">
            {labels.password}
            <input
              aria-label="Пароль"
              type="password"
              autoComplete="new-password"
              {...register("password", {
                required: "Введите пароль",
                maxLength: { value: 4096, message: "Слишком длинное значение" },
              })}
              aria-invalid={!!errors.password}
            />
            {errors.password && (
              <span className="field-error">{errors.password.message}</span>
            )}
          </label>
        )}
        <div className="security-note">
          Пароль не возвращается API. Он не сохраняется в настройках, истории
          операций или query cache. После отправки поле очищается; при ошибке
          введите пароль повторно.
        </div>
        {failure !== undefined && <ErrorBox error={failure} />}
        <div className="form-actions">
          <button className="primary" disabled={isSubmitting} type="submit">
            {isSubmitting ? "Сохранение…" : "Сохранить"}
          </button>
          <button
            type="button"
            disabled={isSubmitting}
            onClick={() => {
              resetField("password");
              onCancel();
            }}
          >
            Отмена
          </button>
        </div>
      </form>
    </section>
  );
}
