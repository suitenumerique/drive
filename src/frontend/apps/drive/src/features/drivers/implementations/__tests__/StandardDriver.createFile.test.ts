import { createHash } from "crypto";
import { APIError } from "@/features/api/APIError";
import { fetchAPI } from "@/features/api/fetchApi";
import type { Item } from "../../types";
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
  abort = jest.fn(() => {
    const listener = this.addEventListener.mock.calls.find(
      ([event]) => event === "abort",
    );
    listener?.[1]();
  });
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

const completeUpload = (xhr: FakeXMLHttpRequest) => {
  Object.assign(xhr, { readyState: 4, status: 200 });
  const onLoad = xhr.addEventListener.mock.calls.find(
    ([event]) => event === "readystatechange",
  )![1];
  onLoad();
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

  it.each([true, false])(
    "reports progress through preparation, upload and confirmation (hash %s)",
    async (hashContent) => {
      const progress: number[] = [];
      const { promise } = new StandardDriver().createFile({
        file,
        filename: file.name,
        hashContent,
        progressHandler: (value) => progress.push(value),
      });
      const xhr = await waitForUpload();
      expect(progress).toEqual(hashContent ? [10] : []);
      const onProgress = xhr.upload.addEventListener.mock.calls[0][1];
      onProgress({ lengthComputable: true, loaded: 1, total: 2 });
      expect(progress.at(-1)).toBe(hashContent ? 50 : 45);

      completeUpload(xhr);
      expect(progress.at(-1)).toBe(90);
      await promise;
      expect(progress.at(-1)).toBe(100);
    },
  );

  it("can cancel during hashing before the driver creates the item", async () => {
    const progressHandler = jest.fn(() => upload.abort());
    const upload = new StandardDriver().createFile({
      file,
      filename: file.name,
      hashContent: true,
      progressHandler,
    });

    await expect(upload.promise).rejects.toMatchObject({ name: "AbortError" });
    expect(fetchAPI).not.toHaveBeenCalled();
    expect(FakeXMLHttpRequest.instances).toHaveLength(0);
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

  it.each([false, true])(
    "only releases a version reservation on a failed PUT (version %s)",
    async (isVersion) => {
      if (isVersion) {
        (fetchAPI as jest.Mock)
          .mockResolvedValueOnce({
            json: async () => ({ policy, upload_token: "reservation" }),
          })
          .mockRejectedValueOnce(new APIError(503));
      }
      const { promise } = new StandardDriver().createFile({
        file,
        filename: file.name,
        versionOf: isVersion ? ({ id: "original" } as Item) : undefined,
      });
      const xhr = await waitForUpload();
      const error = new Error("Network failure");
      const onError = xhr.addEventListener.mock.calls.find(
        ([event]) => event === "error",
      )![1];
      onError(error);

      await expect(promise).rejects.toBe(error);
      const calls = (fetchAPI as jest.Mock).mock.calls;
      if (isVersion) {
        expect(calls.map(([url]) => url)).toEqual([
          "items/original/versions/",
          "items/original/versions/cancel-upload/",
        ]);
        expect(JSON.parse(calls[1][1].body)).toEqual({
          upload_token: "reservation",
        });
      } else {
        expect(calls).toHaveLength(1);
      }
    },
  );

  describe("when adding a version", () => {
    const versionOf = { id: "original" } as Item;
    const upload = () =>
      new StandardDriver().createFile({ file, filename: file.name, versionOf });

    beforeEach(() => {
      (fetchAPI as jest.Mock).mockResolvedValueOnce({
        json: async () => ({ policy, upload_token: "reservation" }),
      });
    });

    it.each([200, 201])(
      "confirms the signed upload and refreshes the file on %s",
      async (status) => {
        (fetchAPI as jest.Mock)
          .mockResolvedValueOnce({ status, json: async () => ({ id: "version" }) })
          .mockResolvedValueOnce({
            json: async () => ({ ...versionOf, size: file.size }),
          });

        const { promise } = upload();
        const xhr = await waitForUpload();
        expect(xhr.headers["x-amz-checksum-sha256"]).toBe(checksum);
        completeUpload(xhr);
        await expect(promise).resolves.toMatchObject({
          id: "original",
          size: file.size,
        });
        const calls = (fetchAPI as jest.Mock).mock.calls;
        expect(calls.map(([url]) => url)).toEqual([
          "items/original/versions/",
          "items/original/versions/upload-ended/",
          "items/original/",
        ]);
        expect(JSON.parse(calls[0][1].body)).toEqual({
          size: file.size,
          upload_hash: hash,
        });
        expect(JSON.parse(calls[1][1].body)).toEqual({
          upload_token: "reservation",
        });
      },
    );

    it("uses the token even if the user cancels during reservation", async () => {
      (fetchAPI as jest.Mock)
        .mockReset()
        .mockImplementationOnce(async () => {
          await transfer.abort();
          return { json: async () => ({ policy, upload_token: "late" }) };
        })
        .mockResolvedValueOnce({ status: 204 });
      const transfer = upload();
      await expect(transfer.promise).rejects.toMatchObject({ name: "AbortError" });
      expect(FakeXMLHttpRequest.instances).toHaveLength(0);
      const calls = (fetchAPI as jest.Mock).mock.calls;
      expect(calls[0][1].signal).toBeUndefined();
      expect(calls[1][0]).toBe("items/original/versions/cancel-upload/");
      expect(JSON.parse(calls[1][1].body)).toEqual({ upload_token: "late" });
    });

    it.each([204, 503])(
      "stops the PUT when the cancellation endpoint returns %s",
      async (status) => {
        if (status === 503) {
          (fetchAPI as jest.Mock).mockRejectedValueOnce(new APIError(status));
        } else {
          (fetchAPI as jest.Mock).mockResolvedValueOnce({ status });
        }
        const transfer = upload();
        const xhr = await waitForUpload();
        await transfer.abort();
        await expect(transfer.promise).rejects.toMatchObject({ name: "AbortError" });
        expect(xhr.abort).toHaveBeenCalledTimes(1);
        expect(fetchAPI).toHaveBeenCalledTimes(2);
        expect(fetchAPI).toHaveBeenLastCalledWith(
          "items/original/versions/cancel-upload/",
          {
            method: "POST",
            body: JSON.stringify({ upload_token: "reservation" }),
            keepalive: true,
          },
          { redirectOn40x: false },
        );
      },
    );

    it("uses a separate request to cancel during confirmation", async () => {
      (fetchAPI as jest.Mock).mockImplementationOnce(async (_, { signal }) => {
        await transfer.abort();
        signal.throwIfAborted();
      });
      const transfer = upload();
      completeUpload(await waitForUpload());
      await expect(transfer.promise).rejects.toMatchObject({ name: "AbortError" });
      expect((fetchAPI as jest.Mock).mock.calls.map(([url]) => url)).toEqual([
        "items/original/versions/",
        "items/original/versions/upload-ended/",
        "items/original/versions/cancel-upload/",
      ]);
    });

    it("never creates a separate file after a concurrent change", async () => {
      const conflict = new APIError(409);
      (fetchAPI as jest.Mock).mockRejectedValueOnce(conflict);
      const { promise } = upload();
      completeUpload(await waitForUpload());
      await expect(promise).rejects.toBe(conflict);
      expect((fetchAPI as jest.Mock).mock.calls.map(([url]) => url)).toEqual([
        "items/original/versions/",
        "items/original/versions/upload-ended/",
        "items/original/versions/cancel-upload/",
      ]);
    });

    it("keeps the confirmed upload successful if the refresh fails", async () => {
      (fetchAPI as jest.Mock)
        .mockResolvedValueOnce({ status: 201 })
        .mockRejectedValueOnce(new APIError(403));
      const { promise } = upload();
      completeUpload(await waitForUpload());
      await expect(promise).resolves.toBe(versionOf);
    });
  });

  it("does not transfer a version without a confirmation token", async () => {
    const { promise } = new StandardDriver().createFile({
      file,
      filename: file.name,
      versionOf: { id: "original" } as Item,
    });
    await expect(promise).rejects.toThrow("Missing version upload token");
    expect(FakeXMLHttpRequest.instances).toHaveLength(0);
  });

  describe("with an upload challenge", () => {
    // The backend asks for the bytes 2 to 4 of "content": "nte".
    const challenged = {
      id: "item-1",
      policy,
      upload_challenge: { offset: 2, length: 3 },
    };
    const proof = createHash("sha256").update("nte").digest("hex");

    const answerChallengeWith = (answer: () => Promise<unknown>) => {
      (fetchAPI as jest.Mock).mockImplementation(async (url: string) =>
        url.endsWith("/upload-challenge/")
          ? answer()
          : { ok: true, json: async () => challenged },
      );
    };

    it("skips the upload when the backend accepts the proof", async () => {
      answerChallengeWith(async () => ({
        ok: true,
        json: async () => ({ id: "item-1", upload_state: "ready" }),
      }));
      const progressHandler = jest.fn();

      const item = await new StandardDriver().createFile({
        file,
        filename: "file.txt",
        hashContent: true,
        progressHandler,
      }).promise;

      expect(item.upload_state).toBe("ready");
      expect(FakeXMLHttpRequest.instances).toHaveLength(0);
      expect(fetchAPI).toHaveBeenCalledTimes(2);
      const [url, init] = (fetchAPI as jest.Mock).mock.calls[1];
      expect(url).toBe("items/item-1/upload-challenge/");
      expect(JSON.parse(init.body)).toEqual({ digest: proof });
      expect(progressHandler.mock.calls).toEqual([[10], [100]]);
    });

    it("uploads the file when the backend refuses the proof", async () => {
      answerChallengeWith(async () => {
        throw new APIError(400, {
          errors: [{ code: "upload_challenge_failed" }],
        });
      });

      const progressHandler = jest.fn();
      const { promise } = new StandardDriver().createFile({
        file,
        filename: "file.txt",
        hashContent: true,
        progressHandler,
      });

      const xhr = await waitForUpload();
      expect(xhr.headers["x-amz-checksum-sha256"]).toBe(checksum);
      expect(xhr.open).toHaveBeenCalledWith("PUT", policy);
      completeUpload(xhr);
      await promise;
      expect((fetchAPI as jest.Mock).mock.calls.map(([url]) => url)).toEqual([
        "items/",
        "items/item-1/upload-challenge/",
        "items/item-1/upload-ended/",
      ]);
      expect(progressHandler.mock.calls).toEqual([[10], [90], [100]]);
    });

    it.each([
      [400, "file_type_not_allowed"],
      [403, "permission_denied"],
      [500, "upload_challenge_failed"],
    ] as const)(
      "stops without a PUT on HTTP %i with %s",
      async (status, code) => {
        const error = new APIError(status, { errors: [{ code }] });
        answerChallengeWith(async () => {
          throw error;
        });

        const { promise } = new StandardDriver().createFile({
          file,
          filename: "file.txt",
          hashContent: true,
        });

        await expect(promise).rejects.toBe(error);
        expect(FakeXMLHttpRequest.instances).toHaveLength(0);
      },
    );

    it("cancels the proof without starting a PUT", async () => {
      answerChallengeWith(async () => {
        const signal = (fetchAPI as jest.Mock).mock.calls[1][1].signal;
        await upload.abort();
        signal.throwIfAborted();
      });
      const upload = new StandardDriver().createFile({
        file,
        filename: "file.txt",
        hashContent: true,
      });
      await expect(upload.promise).rejects.toMatchObject({ name: "AbortError" });
      expect(FakeXMLHttpRequest.instances).toHaveLength(0);
    });
  });
});
