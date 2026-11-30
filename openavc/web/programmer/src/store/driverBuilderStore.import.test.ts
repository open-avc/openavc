import { afterEach, describe, expect, it, vi } from "vitest";
import { parseDriverDefinition } from "./driverBuilderStore.helpers";

/**
 * The import reads a file as the platform reads it: the server parses the
 * text, so a bare `on` arrives as the boolean the installed driver holds
 * (and the checker says to quote), not as the word a browser YAML parser
 * reads.
 */
describe("parseDriverDefinition", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("sends the file's text and holds the definition the server reads", async () => {
    const definition = { id: "acme_widget", name: "Acme Widget", transport: "tcp", values: [true, false] };
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ definition }), {
      status: 200,
      headers: { "content-type": "application/json" },
    }));
    vi.stubGlobal("fetch", fetchMock);

    const text = "id: acme_widget\nname: Acme Widget\ntransport: tcp\nvalues: [on, off]\n";
    await expect(parseDriverDefinition(text)).resolves.toEqual(definition);

    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toMatch(/\/driver-definitions\/parse$/);
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body as string)).toEqual({ text });
  });

  it("rejects with the server's sentence for text that holds no definition", async () => {
    const said = "The file holds no driver definition: its top level is not a YAML mapping.";
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ detail: said }), { status: 422 })));

    await expect(parseDriverDefinition("- acme_widget\n")).rejects.toMatchObject({ status: 422 });
  });
});
