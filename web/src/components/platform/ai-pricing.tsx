type Rates = { input: number; cached: number; output: number };
export type CatalogModel = Rates & { name: string; snapshot: string };
export type Economics = Rates & {
  fx: number;
  multiplier: number;
  net_credit: number;
  max_input: number;
  max_output: number;
  reserve: number;
  overhead: number;
  example: {
    inputs: number;
    outputs: number;
    cost: number;
    credits: number;
    revenue: number;
  };
};
export type Profile = {
  id: string;
  model: string;
  provider: string;
  external: boolean;
  prices: Record<string, number>;
  limits: Partial<Record<"day_cap" | "month_cap" | "parallel", number>>;
  economics?: Economics;
  audio_minute?: number;
  version?: string;
  connection?: string;
  warning?: string;
};

const number = (v: number) =>
  v.toLocaleString("ru", { maximumFractionDigits: 6 });
const dollars = (v: number) => "$" + number(v / 1_000_000);
export const amount = (value?: number) =>
  value === undefined ? "—" : number(value / 1_000_000) + " ₸";
export const tokenRates = (e: Rates) =>
  dollars(e.input) + " / " + dollars(e.output);

export function PriceExample({ profile }: { profile?: Profile }) {
  const e = profile?.economics;
  if (!e) return null;
  const x = e.example;
  return (
    <section className="ai-example">
      <div className="ai-between">
        <strong>
          Пример · {number(x.inputs)} токенов на входе и {number(x.outputs)} на
          выходе
        </strong>
        <b>Цена от ×{e.multiplier}</b>
      </div>
      <dl>
        <div>
          <dt>Себестоимость</dt>
          <dd>{amount(x.cost)}</dd>
        </div>
        <div>
          <dt>Списание у клиента</dt>
          <dd>{number(x.credits)} кр.</dd>
        </div>
        <div>
          <dt>Минимальная выручка</dt>
          <dd>{amount(x.revenue)}</dd>
        </div>
        <div>
          <dt>Остаток после затрат на ИИ</dt>
          <dd>{amount(x.revenue - x.cost)}</dd>
        </div>
      </dl>
      <p>
        Вход и выход за 1 млн токенов · {tokenRates(e)}. Курс расчёта ·{" "}
        {number(e.fx)} ₸ за доллар. За кредит после комиссий · от{" "}
        {amount(e.net_credit)}.
      </p>
      <p>
        До запроса резервируем {e.reserve} кр. за текст до {number(e.max_input)}{" "}
        входных и {number(e.max_output)} выходных токенов. После ответа
        возвращаем разницу. Пример без кэша и аудио.
      </p>
    </section>
  );
}

export function Pricing({
  profiles,
  catalog,
  minimum,
  selected,
  choose,
}: {
  profiles: Profile[];
  catalog: CatalogModel[];
  minimum: number;
  selected: string;
  choose: (id: string) => void;
}) {
  const active = profiles.filter((p) => p.economics);
  const remaining = catalog.filter(
    (m) =>
      !active.some(
        (p) =>
          p.provider === "openai" && [m.name, m.snapshot].includes(p.model),
      ),
  );
  return (
    <div className="ai-content">
      <h3>Стоимость моделей</h3>
      <p className="ai-info">
        Продажа от ×{minimum} к расчётной себестоимости. Для платных запросов
        нужен купленный пакет. Списание округляется вверх до целого кредита. Без
        действующего тарифа или достаточного резерва платный запрос не уйдёт.
      </p>
      {active.length > 0 && (
        <>
          <h3>Подключённые тарифы</h3>
          <p>
            Ставки в долларах за миллион токенов. Пример без кэша и аудио. Выбор
            основной модели вступит в силу после сохранения.
          </p>
          {active.map((p) => {
            const e = p.economics!;
            const x = e.example;
            return (
              <div className="ai-price-card" key={p.id}>
                <div className="ai-between">
                  <strong>
                    {p.version ?? p.model} · {p.connection ?? p.id}
                  </strong>
                  {selected === p.id ? (
                    <b>Основная модель</b>
                  ) : (
                    <button
                      type="button"
                      className="text-button"
                      onClick={() => choose(p.id)}
                    >
                      Сделать основной
                    </button>
                  )}
                </div>
                <p>
                  Вход {dollars(e.input)} · Из кэша {dollars(e.cached)} · Выход{" "}
                  {dollars(e.output)}
                  {e.overhead > 0 && " · Доп. расходы " + amount(e.overhead)}
                  {p.audio_minute &&
                    " · Распознавание минуты " + amount(p.audio_minute)}
                </p>
                <p>
                  {number(x.inputs)} на входе и {number(x.outputs)} на выходе ·
                  затраты {amount(x.cost)} · цена ×{e.multiplier} с округлением
                  ·{" "}
                  <strong>
                    {x.credits} кр. (от {amount(x.revenue)})
                  </strong>
                </p>
              </div>
            );
          })}
        </>
      )}
      {remaining.length > 0 && (
        <>
          <h3>Каталог OpenAI · без активного тарифа</h3>
          <p>
            Стандартные цены в долларах за 1 млн токенов. В примере 1 000
            токенов на входе и 500 на выходе. Цена до округления в кредиты, без
            дополнительных расходов.
          </p>
          <div className="ai-rate-row ai-heading" aria-hidden="true">
            <span>Модель</span>
            <span>Вход</span>
            <span>Кэш</span>
            <span>Выход</span>
            <span>Затраты</span>
            <span>Цена ×{minimum}</span>
          </div>
          {remaining.map((m) => {
            const cost = (m.input * 1000 + m.output * 500) / 1_000_000;
            const option = profiles.find((p) => p.version === m.name);
            return (
              <div key={m.name} className="ai-rate-row">
                <div>
                  <a
                    target="_blank"
                    rel="noopener noreferrer"
                    href={
                      "https://developers.openai.com/api/docs/models/" +
                      encodeURIComponent(m.name)
                    }
                  >
                    {m.name}
                  </a>
                  {option && (
                    <button
                      type="button"
                      className="text-button"
                      disabled={selected === option.id}
                      onClick={() => choose(option.id)}
                    >
                      {selected === option.id ? "Выбрана" : "Выбрать"}
                    </button>
                  )}
                </div>
                <span data-label="Вход">{dollars(m.input)}</span>
                <span data-label="Кэш">{dollars(m.cached)}</span>
                <span data-label="Выход">{dollars(m.output)}</span>
                <span data-label="Затраты">{dollars(cost)}</span>
                <strong data-label={"Цена ×" + minimum}>
                  {dollars(cost * minimum)}
                </strong>
              </div>
            );
          })}
          <p>
            Для подключения администратор сервера указывает профиль, ключ
            OpenAI, актуальный курс и бюджеты. Название модели открывает
            страницу провайдера для сверки ставок.
          </p>
        </>
      )}
    </div>
  );
}
