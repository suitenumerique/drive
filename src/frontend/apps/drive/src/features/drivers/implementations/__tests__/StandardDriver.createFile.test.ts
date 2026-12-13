import { fetchAPI } from "@/features/api/fetchApi";
import { StandardDriver } from "../StandardDriver";

const policy =
  "https://example.com/upload?X-Amz-SignedHeaders=content-length%3Bhost%3Bx-amz-checksum-sha256";

jest.mock("@/features/api/fetchApi", () => ({
  fetchAPI: jest.fn(),
}));

class FakeXMLHttpRequest {
  static instances: FakeXMLHttpRequest[] = [];
  headers: Record<string, string> = {};
  upload = { addEventListener: jest.fn() };
  open = jest.fn();
  send = jest.fn();
  abort = jest.fn();
  addEventListener = jest.fn();

  constructor() {
    FakeXMLHttpRequest.instances.push(this);
  }

  setRequestHeader(name: string, value: string) {
    this.headers[name] = value;
  }
}

// Wait until the driver sends the file to the storage.
const waitForUpload = async () => {
  while (FakeXMLHttpRequest.instances.length === 0) {
    await new Promise((resolve) => setTimeout(resolve, 1));
  }
  return FakeXMLHttpRequest.instances[0];
};

describe("StandardDriver.createFile", () => {
  const originalXMLHttpRequest = global.XMLHttpRequest;
  const file = new File(["content"], "file.txt", { type: "text/plain" });
  // SHA-256 of "content", in hexadecimal and in base64.
  const hash =
    "ed7002b439e9ac845f22357d822bac1444730fbdb6016d3ec9432297b9ec9f73";
  const checksum = "7XACtDnprIRfIjV9giusFERzD722AW0+yUMil7nsn3M=";

  beforeEach(() => {
    FakeXMLHttpRequest.instances = [];
    global.XMLHttpRequest =
      FakeXMLHttpRequest as unknown as typeof XMLHttpRequest;
    (fetchAPI as jest.Mock).mockReset().mockResolvedValue({
      ok: true,
      json: async () => ({ id: "item-1", policy }),
    });
  });

  afterEach(() => {
    global.XMLHttpRequest = originalXMLHttpRequest;
  });

  it("sends the hash of the content when the driver must compute it", async () => {
    new StandardDriver().createFile({
      file,
      filename: "file.txt",
      hashContent: true,
    });

    const xhr = await waitForUpload();
    const body = JSON.parse((fetchAPI as jest.Mock).mock.calls[0][1].body);
    expect(body.upload_hash).toBe(hash);
    expect(xhr.headers["x-amz-checksum-sha256"]).toBe(checksum);
  });

  it("sends no hash by default", async () => {
    new StandardDriver().createFile({ file, filename: "file.txt" });

    const xhr = await waitForUpload();
    const body = JSON.parse((fetchAPI as jest.Mock).mock.calls[0][1].body);
    expect(body).not.toHaveProperty("upload_hash");
    expect(xhr.headers).not.toHaveProperty("x-amz-checksum-sha256");
  });
});
