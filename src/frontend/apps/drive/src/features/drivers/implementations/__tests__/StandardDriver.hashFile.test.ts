import { createHash } from "crypto";
import { hashFile } from "../StandardDriver";

describe("hashFile", () => {
  // Larger than one chunk of the file stream.
  const content = Buffer.alloc(300 * 1024, "content");
  const file = new File([content], "file.bin");

  it("returns the SHA-256 of the content in lowercase hexadecimal", async () => {
    expect(await hashFile(file)).toBe(
      createHash("sha256").update(content).digest("hex"),
    );
  });

  it("returns the SHA-256 of an empty file", async () => {
    expect(await hashFile(new File([], "empty.bin"))).toBe(
      createHash("sha256").digest("hex"),
    );
  });

  it("reports the total bytes read after each chunk", async () => {
    const input = new File(["abc"], "file.txt");
    jest.spyOn(input, "stream").mockReturnValue(
      new ReadableStream({
        start(controller) {
          controller.enqueue(new Uint8Array([97]));
          controller.enqueue(new Uint8Array([98, 99]));
          controller.close();
        },
      }),
    );
    const progress: number[] = [];

    await hashFile(input, undefined, (bytes) => progress.push(bytes));

    expect(progress).toEqual([1, 3]);
  });

  it("stops when the upload is aborted", async () => {
    await expect(hashFile(file, () => true)).rejects.toMatchObject({
      name: "AbortError",
    });
  });
});
