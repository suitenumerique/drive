import { delay, http, HttpResponse } from "msw";

/**
 * A fake Drive API for the stories. Its handlers are registered when the MSW
 * worker starts, so that they survive the handler reset the addon runs
 * between renders: a story only picks the dataset it answers with, through
 * its `driveApi` parameter.
 */
export type DriveApiDataset = "loaded" | "few" | "empty" | "loading";

// Kept on window rather than in this module: after a hot reload of this file,
// the worker still answers with the handlers it started with, which must read
// the dataset of the current story too.
const store = window as Window & { driveApiDataset?: DriveApiDataset };

export const setDriveApiDataset = (value: DriveApiDataset = "loaded") => {
  store.driveApiDataset = value;
};

const getDataset = () => store.driveApiDataset ?? "loaded";

const UPDATED_AT = "2026-12-01T10:00:00Z";

const makeItem = (
  id: string,
  title: string,
  type: "file" | "folder",
  parentPath = "",
) => ({
  id,
  title,
  filename: title,
  type,
  creator: { id: "user-1", full_name: "Camille Dupont", short_name: "Camille" },
  path: parentPath ? `${parentPath}.${id}` : id,
  updated_at: UPDATED_AT,
  created_at: UPDATED_AT,
  description: "",
  upload_state: "ready",
  mimetype: type === "file" ? "application/pdf" : undefined,
  size: type === "file" ? 120_000 : undefined,
  numchild: type === "folder" ? 1 : 0,
  numchild_folder: 0,
  nb_accesses: 1,
  user_role: "owner",
  user_roles: ["owner"],
  link_reach: "restricted",
  link_role: "reader",
  ancestors_link_reach: null,
  ancestors_link_role: null,
  computed_link_reach: "restricted",
  computed_link_role: "reader",
  abilities: {
    accesses_manage: true,
    accesses_view: true,
    children_create: true,
    children_list: true,
    destroy: true,
    export: true,
    favorite: true,
    invite_owner: true,
    link_configuration: true,
    media_auth: true,
    move: true,
    link_select_options: {},
    partial_update: true,
    duplicate: true,
    restore: true,
    retrieve: true,
    tree: true,
    update: true,
    upload_ended: true,
  },
});

type MockItem = ReturnType<typeof makeItem>;

const PROJECTS = makeItem("projects", "Projects", "folder");
const EMPTY_FOLDER = makeItem("empty", "Empty folder", "folder");
const FILES = Array.from({ length: 40 }, (_, index) =>
  makeItem(`file-${index + 1}`, `Report ${index + 1}.pdf`, "file"),
);
const ROOT = [PROJECTS, EMPTY_FOLDER, ...FILES];
const ARCHIVES = makeItem("archives", "Archives", "folder", PROJECTS.path);
const CHILDREN: Record<string, MockItem[]> = {
  projects: [
    ARCHIVES,
    makeItem("budget", "Budget 2026.pdf", "file", PROJECTS.path),
    makeItem("roadmap", "Roadmap.pdf", "file", PROJECTS.path),
  ],
  archives: [makeItem("budget-2025", "Budget 2025.pdf", "file", ARCHIVES.path)],
  empty: [],
};
const ALL = [...ROOT, ...Object.values(CHILDREN).flat()];

const page = (results: MockItem[]) =>
  HttpResponse.json({
    count: results.length,
    next: null,
    previous: null,
    results,
  });

export const driveApiHandlers = [
  // The app tree, read by GlobalExplorerProvider.
  http.get("*/api/v1.0/items/", () => page([])),
  http.get("*/api/v1.0/items/favorites/", () => page([])),
  http.get("*/api/v1.0/items/recents/", async () => {
    if (getDataset() === "loading") {
      await delay("infinite");
    }
    if (getDataset() === "empty") {
      return page([]);
    }
    return page(getDataset() === "few" ? ROOT.slice(0, 3) : ROOT);
  }),
  http.get("*/api/v1.0/items/search/", ({ request }) => {
    const title = new URL(request.url).searchParams.get("title") ?? "";
    return page(
      ALL.filter((item) =>
        item.title.toLowerCase().includes(title.toLowerCase()),
      ),
    );
  }),
  http.get("*/api/v1.0/items/:id/children/", async ({ params }) => {
    if (getDataset() === "loading") {
      await delay("infinite");
    }
    return page(CHILDREN[params.id as string] ?? []);
  }),
  // The folder and its ancestors, from the root: their ids make its path.
  http.get("*/api/v1.0/items/:id/breadcrumb/", ({ params }) => {
    const item = ALL.find(({ id }) => id === params.id);
    const ancestors = (item?.path.split(".") ?? []).map((id) =>
      ALL.find((candidate) => candidate.id === id)!,
    );
    return HttpResponse.json(
      ancestors.map(({ id, title, path }, depth) => ({
        id,
        title,
        path,
        depth,
        main_workspace: false,
      })),
    );
  }),
  // Declared last: the routes above, such as recents/, also match :id/.
  http.get("*/api/v1.0/items/:id/", ({ params }) => {
    const item = ALL.find(({ id }) => id === params.id);
    return item
      ? HttpResponse.json(item)
      : new HttpResponse(null, { status: 404 });
  }),
];
