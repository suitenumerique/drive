import { uploadFile } from "../StandardDriver";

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

describe("uploadFile", () => {
  const originalXMLHttpRequest = global.XMLHttpRequest;
  const file = new File(["content"], "file.txt", { type: "text/plain" });

  beforeEach(() => {
    FakeXMLHttpRequest.instances = [];
    global.XMLHttpRequest =
      FakeXMLHttpRequest as unknown as typeof XMLHttpRequest;
  });

  afterEach(() => {
    global.XMLHttpRequest = originalXMLHttpRequest;
  });

  it("does not send an ACL header when the ACL is undefined", () => {
    uploadFile("https://example.com/upload", file, undefined, jest.fn());
    expect(FakeXMLHttpRequest.instances[0].headers).not.toHaveProperty(
      "X-amz-acl",
    );
  });

  it("sends the configured ACL header", () => {
    uploadFile(
      "https://example.com/upload",
      file,
      "bucket-owner-full-control",
      jest.fn(),
    );
    expect(FakeXMLHttpRequest.instances[0].headers["X-amz-acl"]).toBe(
      "bucket-owner-full-control",
    );
  });

  it("does not send an ACL header when the ACL is empty", () => {
    uploadFile("https://example.com/upload", file, "", jest.fn());
    expect(FakeXMLHttpRequest.instances[0].headers).not.toHaveProperty(
      "X-amz-acl",
    );
  });

  // SHA-256 of "content", in hexadecimal and in base64.
  const hash =
    "ed7002b439e9ac845f22357d822bac1444730fbdb6016d3ec9432297b9ec9f73";
  const checksum = "7XACtDnprIRfIjV9giusFERzD722AW0+yUMil7nsn3M=";
  const signedUrl =
    "https://example.com/upload?X-Amz-SignedHeaders=content-length%3Bhost%3Bx-amz-checksum-sha256";

  it("sends the checksum of the file when the policy signs it", () => {
    uploadFile(signedUrl, file, undefined, jest.fn(), hash);
    expect(
      FakeXMLHttpRequest.instances[0].headers["x-amz-checksum-sha256"],
    ).toBe(checksum);
  });

  it("does not send a checksum when the policy does not sign it", () => {
    uploadFile(
      "https://example.com/upload?X-Amz-SignedHeaders=content-length%3Bhost",
      file,
      undefined,
      jest.fn(),
      hash,
    );
    expect(FakeXMLHttpRequest.instances[0].headers).not.toHaveProperty(
      "x-amz-checksum-sha256",
    );
  });

  it("does not send a checksum without the hash of the file", () => {
    uploadFile(signedUrl, file, undefined, jest.fn());
    expect(FakeXMLHttpRequest.instances[0].headers).not.toHaveProperty(
      "x-amz-checksum-sha256",
    );
  });
});
