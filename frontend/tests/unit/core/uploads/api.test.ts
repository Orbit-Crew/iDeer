import { describe, expect, test, vi, beforeEach, afterEach } from "vitest";

vi.mock("@/core/api/fetcher", () => ({
  fetch: vi.fn(),
}));

vi.mock("@/core/config", () => ({
  getBackendBaseURL: vi.fn(() => "http://localhost:8000"),
}));

import { fetch } from "@/core/api/fetcher";
import {
  deleteUploadedFile,
  listUploadedFiles,
  uploadFiles,
} from "@/core/uploads/api";

const mockFetch = fetch as ReturnType<typeof vi.fn>;

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    statusText: status >= 400 ? "Error" : "OK",
    headers: { "Content-Type": "application/json" },
  });
}

async function uploadError(response: Response): Promise<Error> {
  mockFetch.mockResolvedValueOnce(response);

  let thrown: unknown;
  try {
    await uploadFiles("thread-1", []);
  } catch (error) {
    thrown = error;
  }

  expect(thrown).toBeInstanceOf(Error);
  return thrown as Error;
}

beforeEach(() => {
  mockFetch.mockReset();
});

afterEach(() => {
  vi.clearAllMocks();
});

describe("uploadFiles", () => {
  test("sends POST request with FormData containing files", async () => {
    const mockResponse = {
      ok: true,
      json: () =>
        Promise.resolve({
          success: true,
          files: [
            {
              filename: "test.txt",
              size: 100,
              path: "/uploads/test.txt",
              virtual_path: "/test.txt",
              artifact_url: "/api/artifacts/test.txt",
            },
          ],
          message: "Uploaded",
        }),
    };
    mockFetch.mockResolvedValue(mockResponse);

    const file = new File(["content"], "test.txt", { type: "text/plain" });
    const result = await uploadFiles("thread-123", [file]);

    expect(mockFetch).toHaveBeenCalledWith(
      "http://localhost:8000/api/threads/thread-123/uploads",
      expect.objectContaining({ method: "POST" }),
    );
    expect(result.success).toBe(true);
    expect(result.files).toHaveLength(1);
    expect(result.files[0]?.filename).toBe("test.txt");
  });

  test("sends multiple files in FormData", async () => {
    mockFetch.mockResolvedValue({
      ok: true,
      json: () =>
        Promise.resolve({ success: true, files: [], message: "Uploaded" }),
    });

    const file1 = new File(["a"], "a.txt", { type: "text/plain" });
    const file2 = new File(["b"], "b.txt", { type: "text/plain" });
    await uploadFiles("thread-123", [file1, file2]);

    expect(mockFetch).toHaveBeenCalledWith(
      expect.stringContaining("/api/threads/thread-123/uploads"),
      expect.anything(),
    );
  });

  test("throws the gateway detail when response is not ok", async () => {
    mockFetch.mockResolvedValue(
      new Response(JSON.stringify({ detail: "Upload failed" }), {
        status: 500,
        statusText: "Error",
      }),
    );

    const file = new File(["content"], "test.txt", { type: "text/plain" });
    await expect(uploadFiles("thread-123", [file])).rejects.toThrow(
      "Upload failed",
    );
  });

  test("returns a successful upload response unchanged", async () => {
    const result = {
      success: true,
      files: [],
      message: "Successfully uploaded 0 file(s)",
      skipped_files: [],
    };
    mockFetch.mockResolvedValueOnce(jsonResponse(200, result));

    await expect(uploadFiles("thread-1", [])).resolves.toEqual(result);
  });

  test.each([
    ["all skipped", []],
    [
      "partially uploaded",
      [
        {
          filename: "accepted.txt",
          size: 5,
          path: "/data/uploads/accepted.txt",
          virtual_path: "/mnt/user-data/uploads/accepted.txt",
          artifact_url: "/api/threads/thread-1/artifacts/accepted.txt",
        },
      ],
    ],
  ])("rejects an unsuccessful HTTP 200 upload (%s)", async (_label, files) => {
    const message = `Successfully uploaded ${files.length} file(s); skipped 1 unsafe file(s)`;
    const error = await uploadError(
      jsonResponse(200, {
        success: false,
        files,
        message,
        skipped_files: ["report.pdf"],
      }),
    );

    expect(error.message).toContain("Upload incomplete");
    expect(error.message).toContain(message);
  });

  test("uses the upload fallback when an unsuccessful response has no message", async () => {
    const error = await uploadError(
      jsonResponse(200, {
        success: false,
        files: [],
        message: "",
        skipped_files: ["report.pdf"],
      }),
    );

    expect(error.message).toBe("Upload failed");
  });

  test("uses the upload fallback when an unsuccessful response omits the message", async () => {
    const error = await uploadError(
      jsonResponse(200, {
        success: false,
        files: [],
        skipped_files: ["report.pdf"],
      }),
    );

    expect(error.message).toBe("Upload failed");
  });

  test("preserves string error details", async () => {
    const error = await uploadError(
      jsonResponse(413, { detail: "File exceeds the upload limit" }),
    );

    expect(error.message).toBe("File exceeds the upload limit");
  });

  test("formats FastAPI validation error details", async () => {
    const error = await uploadError(
      jsonResponse(422, {
        detail: [
          {
            type: "missing",
            loc: ["body", "files"],
            msg: "Field required",
            input: null,
          },
          {
            type: "value_error",
            loc: ["body", "files", 0],
            msg: "File is empty",
            input: "",
          },
        ],
      }),
    );

    expect(error.message).toBe(
      "body.files: Field required; body.files.0: File is empty",
    );
    expect(error.message).not.toContain("[object Object]");
  });

  test("serializes object error details", async () => {
    const error = await uploadError(
      jsonResponse(400, {
        detail: { code: "invalid_archive", reason: "Archive is corrupt" },
      }),
    );

    expect(error.message).toBe(
      '{"code":"invalid_archive","reason":"Archive is corrupt"}',
    );
    expect(error.message).not.toContain("[object Object]");
  });

  test.each([
    [
      "object",
      { msg: "Archive rejected", code: "invalid_archive", retryable: false },
      '{"msg":"Archive rejected","code":"invalid_archive","retryable":false}',
    ],
    [
      "array",
      [{ msg: "Archive rejected", code: "invalid_archive", retryable: false }],
      '[{"msg":"Archive rejected","code":"invalid_archive","retryable":false}]',
    ],
  ])(
    "serializes a generic %s detail containing msg without a validation loc",
    async (_label, detail, expected) => {
      const error = await uploadError(jsonResponse(400, { detail }));

      expect(error.message).toBe(expected);
      expect(error.message).not.toContain("[object Object]");
    },
  );

  test.each([
    ["missing", {}],
    ["null", { detail: null }],
    ["blank string", { detail: "   " }],
    ["empty array", { detail: [] }],
    ["empty object", { detail: {} }],
    ["unexpected scalar", { detail: 42 }],
  ])("uses the upload fallback for %s detail", async (_label, body) => {
    const error = await uploadError(jsonResponse(400, body));

    expect(error.message).toBe("Upload failed");
  });

  test("uses the upload fallback for non-JSON responses", async () => {
    const error = await uploadError(
      new Response("Bad Gateway", {
        status: 502,
        headers: { "Content-Type": "text/plain" },
      }),
    );

    expect(error.message).toBe("Upload failed");
  });
});

describe("listUploadedFiles", () => {
  test("sends GET request to list endpoint", async () => {
    const mockData = {
      files: [
        {
          filename: "doc.pdf",
          size: 1024,
          path: "/uploads/doc.pdf",
          virtual_path: "/doc.pdf",
          artifact_url: "/api/artifacts/doc.pdf",
        },
      ],
      count: 1,
    };
    mockFetch.mockResolvedValue({
      ok: true,
      json: () => Promise.resolve(mockData),
    });

    const result = await listUploadedFiles("thread-456");

    expect(mockFetch).toHaveBeenCalledWith(
      "http://localhost:8000/api/threads/thread-456/uploads/list",
    );
    expect(result.count).toBe(1);
    expect(result.files[0]?.filename).toBe("doc.pdf");
  });

  test("throws the gateway detail when response is not ok", async () => {
    mockFetch.mockResolvedValue(
      new Response(JSON.stringify({ detail: "Thread not found" }), {
        status: 404,
        statusText: "Error",
      }),
    );

    await expect(listUploadedFiles("thread-456")).rejects.toThrow(
      "Thread not found",
    );
  });

  test("returns empty files list", async () => {
    mockFetch.mockResolvedValue({
      ok: true,
      json: () => Promise.resolve({ files: [], count: 0 }),
    });

    const result = await listUploadedFiles("thread-789");
    expect(result.files).toEqual([]);
    expect(result.count).toBe(0);
  });
});

describe("deleteUploadedFile", () => {
  test("sends DELETE request for specific file", async () => {
    mockFetch.mockResolvedValue({
      ok: true,
      json: () => Promise.resolve({ success: true, message: "Deleted" }),
    });

    const result = await deleteUploadedFile("thread-123", "test.txt");

    expect(mockFetch).toHaveBeenCalledWith(
      "http://localhost:8000/api/threads/thread-123/uploads/test.txt",
      { method: "DELETE" },
    );
    expect(result.success).toBe(true);
    expect(result.message).toBe("Deleted");
  });

  test("throws the gateway detail when response is not ok", async () => {
    mockFetch.mockResolvedValue(
      new Response(JSON.stringify({ detail: "File not found" }), {
        status: 404,
        statusText: "Error",
      }),
    );

    await expect(
      deleteUploadedFile("thread-123", "missing.txt"),
    ).rejects.toThrow("File not found");
  });

  test("encodes uploaded filenames in delete request paths", async () => {
    mockFetch.mockResolvedValueOnce(
      jsonResponse(200, {
        success: true,
        message: "Deleted report#1?.txt",
      }),
    );

    await expect(
      deleteUploadedFile("thread-1", "report#1?.txt"),
    ).resolves.toEqual({
      success: true,
      message: "Deleted report#1?.txt",
    });

    expect(mockFetch).toHaveBeenCalledWith(
      "http://localhost:8000/api/threads/thread-1/uploads/report%231%3F.txt",
      { method: "DELETE" },
    );
  });
});
