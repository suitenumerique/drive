import "./App.css";
import {
  openPicker,
  type Item,
  type PickerConfig,
  type PickerResult,
} from "@gouvfr-lasuite/drive-sdk";
import {
  Alert,
  Badge,
  Button,
  Radio,
  RadioGroup,
  SimpleDataGrid,
  Spinner,
  TextArea,
  VariantType,
} from "@gouvfr-lasuite/ui-components";
import { useState } from "react";

const BASE_CONFIG = {
  url: "http://localhost:3000/sdk",
  apiUrl: "http://localhost:8071/api/v1.0",
};

const Scenario = {
  LINK: "link",
  RECIPIENTS: "recipients",
  SERVICE: "service",
} as const;
type Scenario = (typeof Scenario)[keyof typeof Scenario];

const SCENARIOS: Record<
  Scenario,
  { label: string; description: string; badge: string }
> = {
  [Scenario.LINK]: {
    label: "Share via link",
    description:
      "No recipients are given: the share modal only offers to open the link of the files, or to add them as they are.",
    badge: "Link",
  },
  [Scenario.RECIPIENTS]: {
    label: "Share with recipients",
    description:
      "The app gives the people it sends the files to, e.g. the recipients of an email: the share modal also offers to share the files with them.",
    badge: "Recipients",
  },
  [Scenario.SERVICE]: {
    label: "Service, share modal disabled",
    description:
      "skipShareModal is set: the files are handed over without any change to their sharing. For a service, like an AI assistant, downloading them on behalf of the user with their access token.",
    badge: "Service",
  },
};

const parseEmails = (value: string) =>
  value
    .split(/[\s,;]+/)
    .map((email) => email.trim())
    .filter(Boolean);

// The scenario can be preselected from the URL, e.g. by the e2e tests:
// ?scenario=recipients&recipients=a@example.com,b@example.com
const getInitialState = () => {
  const params = new URLSearchParams(window.location.search);
  const scenario = Object.values(Scenario).includes(
    params.get("scenario") as Scenario,
  )
    ? (params.get("scenario") as Scenario)
    : Scenario.LINK;
  const recipients = params.get("recipients")
    ? parseEmails(params.get("recipients")!).join("\n")
    : "colleague@example.com";
  return { scenario, recipients };
};

const getConfig = (
  scenario: Scenario,
  recipients: string,
): Partial<PickerConfig> => {
  switch (scenario) {
    case Scenario.RECIPIENTS:
      return {
        ...BASE_CONFIG,
        recipients: parseEmails(recipients).map((email) => ({ email })),
      };
    case Scenario.SERVICE:
      return { ...BASE_CONFIG, skipShareModal: true };
    default:
      return BASE_CONFIG;
  }
};

// A type alias, unlike the Item interface, fits the rows of the data grid.
type ItemRow = Pick<Item, "id" | "title" | "size" | "url">;

type PickedFiles = {
  scenario: Scenario;
  result: PickerResult;
};

const formatSize = (size?: number) => {
  if (!size) {
    return "-";
  }
  const units = ["B", "KB", "MB", "GB"];
  const exponent = Math.min(
    Math.floor(Math.log(size) / Math.log(1024)),
    units.length - 1,
  );
  return `${(size / 1024 ** exponent).toFixed(exponent ? 1 : 0)} ${units[exponent]}`;
};

function App() {
  const [initialState] = useState(getInitialState);
  const [scenario, setScenario] = useState(initialState.scenario);
  const [recipients, setRecipients] = useState(initialState.recipients);
  const [picking, setPicking] = useState(false);
  const [lastPick, setLastPick] = useState<PickedFiles | null>(null);

  const config = getConfig(scenario, recipients);

  const pick = async () => {
    setPicking(true);
    const result = await openPicker(config);
    setLastPick({ scenario, result });
    setPicking(false);
  };

  return (
    <main className="consumer">
      <header className="consumer__header">
        <h1>Drive SDK demo</h1>
        <p>
          Pick files in Drive from another app. Drive never changes the sharing
          of a picked file without asking the user first.
        </p>
      </header>

      <section className="consumer__card">
        <h2>1. Choose a scenario</h2>
        <RadioGroup aria-label="Scenario" className="consumer__scenarios">
          {Object.values(Scenario).map((value) => (
            <div key={value}>
              <Radio
                name="scenario"
                value={value}
                checked={scenario === value}
                onChange={() => setScenario(value)}
                label={SCENARIOS[value].label}
                text={SCENARIOS[value].description}
                fullWidth
              />
              {value === Scenario.RECIPIENTS &&
                scenario === Scenario.RECIPIENTS && (
                  <div className="consumer__recipients">
                    <TextArea
                      label="Recipients"
                      text="One email per line"
                      value={recipients}
                      onChange={(event) => setRecipients(event.target.value)}
                      rows={3}
                      fullWidth
                    />
                  </div>
                )}
            </div>
          ))}
        </RadioGroup>
        <p className="consumer__hint">Configuration given to openPicker:</p>
        <pre className="consumer__config" aria-label="Picker configuration">
          {JSON.stringify(config, null, 2)}
        </pre>
      </section>

      <section className="consumer__card">
        <h2>2. Pick files</h2>
        <div className="consumer__actions">
          <Button
            onClick={pick}
            disabled={picking}
            icon={picking ? <Spinner size="sm" /> : undefined}
          >
            {picking ? "Picking..." : "Open picker"}
          </Button>
        </div>
        {lastPick?.result.type === "cancelled" && (
          <Alert type={VariantType.NEUTRAL}>
            <h3>Cancelled :(</h3>
          </Alert>
        )}
        {lastPick?.result.type === "picked" && (
          <PickedItems
            scenario={lastPick.scenario}
            items={lastPick.result.items ?? []}
          />
        )}
      </section>
    </main>
  );
}

const PickedItems = ({
  scenario,
  items,
}: {
  scenario: Scenario;
  items: Item[];
}) => (
  <>
    <Alert type={VariantType.SUCCESS}>
      <h3>Selected items:</h3>
    </Alert>
    {scenario === Scenario.SERVICE && (
      <p className="consumer__hint">
        The sharing of these files was left untouched: a service downloads their
        URL with the header Authorization: Bearer &lt;access token&gt;.
      </p>
    )}
    <SimpleDataGrid<ItemRow>
      rows={items.map(({ id, title, size, url }) => ({ id, title, size, url }))}
      columns={[
        { field: "title", headerName: "File" },
        {
          id: "size",
          headerName: "Size",
          size: 90,
          renderCell: ({ row }) => formatSize(row.size),
        },
        {
          id: "scenario",
          headerName: "Scenario",
          size: 110,
          renderCell: () => (
            <Badge type="info">{SCENARIOS[scenario].badge}</Badge>
          ),
        },
        {
          id: "url",
          headerName: "URL",
          renderCell: ({ row }) => (
            <a className="consumer__url" href={row.url}>
              {row.url}
            </a>
          ),
        },
      ]}
    />
  </>
);

export default App;
