import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { SearchForm } from "@/components/SearchForm";
import { clearCatalogue } from "@/lib/catalogue";

import { fakeCatalogue } from "../fakeFetch";
import { manifest } from "../sample";

const navigation = vi.hoisted(() => ({ push: vi.fn(), query: "" }));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: navigation.push }),
  useSearchParams: () => new URLSearchParams(navigation.query),
}));

let site: ReturnType<typeof fakeCatalogue>;
const user = userEvent.setup();

beforeEach(() => {
  clearCatalogue();
  site = fakeCatalogue();
  navigation.push.mockReset();
  navigation.query = "";
});

const group = (name: string) => screen.getByRole("group", { name });
const lens = (name: string) => screen.getAllByRole("textbox", { name })[0];
const bridge = (name: string) => screen.getAllByRole("textbox", { name }).at(-1)!;
const submit = () => user.click(screen.getByRole("button", { name: "Find glasses" }));

async function choose(name: string) {
  await user.click(await screen.findByRole("radio", { name }));
}

describe("SearchForm", () => {
  it("offers only the groups that have frames", async () => {
    render(<SearchForm />);
    expect(await screen.findByRole("radio", { name: "Men" })).toBeInTheDocument();
    expect(screen.queryByRole("radio", { name: "Kids" })).not.toBeInTheDocument();
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  });

  it("shows the real limits and starts downloading once a group is chosen", async () => {
    render(<SearchForm />);
    await choose("Women");
    expect(group("Lens width")).toHaveTextContent("Available from 48 to 58 mm");
    expect(group("Bridge width")).toHaveTextContent("Available from 16 to 20 mm");
    expect(site.requests).toContain("women-1.111111111111.json");
  });

  it("searches for exact sizes", async () => {
    render(<SearchForm />);
    await choose("Women");
    await user.type(lens("Size in mm"), "52");
    await user.type(bridge("Size in mm"), "18{Enter}");
    expect(navigation.push).toHaveBeenCalledWith("/results?gender=women&lens=52&bridge=18");
  });

  it("starts a range at its widest, and searches for it", async () => {
    render(<SearchForm />);
    await choose("Women");
    for (const range of screen.getAllByRole("radio", { name: "Range" })) await user.click(range);
    expect(lens("Minimum in mm")).toHaveValue("48");
    await user.clear(lens("Maximum in mm"));
    await user.type(lens("Maximum in mm"), "54");
    await submit();
    expect(navigation.push).toHaveBeenCalledWith("/results?gender=women&lens=48-54&bridge=16-20");
  });

  it("searches by one size, leaving the other as any", async () => {
    render(<SearchForm />);
    await choose("Women");
    const [, , anyBridge] = within(group("Bridge width")).getAllByRole("radio");
    await user.click(anyBridge);
    expect(within(group("Bridge width")).queryByRole("textbox")).not.toBeInTheDocument();
    await user.type(lens("Size in mm"), "52");
    await submit();
    expect(navigation.push).toHaveBeenCalledWith("/results?gender=women&lens=52");
  });

  it("needs at least one size", async () => {
    render(<SearchForm />);
    await choose("Women");
    for (const any of screen.getAllByRole("radio", { name: "Any" })) await user.click(any);
    await submit();
    expect(navigation.push).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toHaveTextContent("Choose a lens width, a bridge width or both.");
    await user.click(screen.getAllByRole("radio", { name: "Exact" })[0]);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("explains mistakes, focuses the first one and clears it once fixed", async () => {
    render(<SearchForm />);
    await choose("Women");
    await user.type(lens("Size in mm"), "90");
    expect(lens("Size in mm")).toBeValid();

    await submit();
    expect(navigation.push).not.toHaveBeenCalled();
    expect(lens("Size in mm")).toHaveFocus();
    expect(lens("Size in mm")).toBeInvalid();
    expect(lens("Size in mm")).toHaveAccessibleDescription("Enter a whole number from 48 to 58.");
    expect(bridge("Size in mm")).toBeInvalid();

    await user.clear(lens("Size in mm"));
    await user.type(lens("Size in mm"), "52");
    expect(lens("Size in mm")).toBeValid();
    await submit();
    expect(bridge("Size in mm")).toHaveFocus();
  });

  it("keeps valid sizes and adjusts others when the group changes", async () => {
    render(<SearchForm />);
    await choose("Women");
    await user.type(lens("Size in mm"), "56");
    await user.type(bridge("Size in mm"), "16");
    await choose("Men");
    expect(lens("Size in mm")).toHaveValue("56");
    expect(bridge("Size in mm")).toHaveValue("19");
  });

  it("works with the keyboard alone", async () => {
    render(<SearchForm />);
    await screen.findByRole("radio", { name: "Men" });
    await user.tab();
    await user.keyboard("[ArrowRight]");
    expect(screen.getByRole("radio", { name: "Women" })).toBeChecked();
    await user.tab();
    expect(screen.getAllByRole("radio", { name: "Exact" })[0]).toHaveFocus();
    await user.tab();
    await user.keyboard("52");
    await user.tab();
    await user.tab();
    await user.keyboard("18{Enter}");
    expect(navigation.push).toHaveBeenCalledWith("/results?gender=women&lens=52&bridge=18");
  });

  it("fills in the previous search", async () => {
    navigation.query = "gender=women&lens=50-54&bridge=18";
    render(<SearchForm />);
    expect(await screen.findByRole("radio", { name: "Women" })).toBeChecked();
    expect(lens("Minimum in mm")).toHaveValue("50");
    expect(lens("Maximum in mm")).toHaveValue("54");
    expect(bridge("Size in mm")).toHaveValue("18");
  });

  it("fills in a previous search that left a size as any", async () => {
    navigation.query = "gender=women&bridge=18";
    render(<SearchForm />);
    await screen.findByRole("radio", { name: "Women" });
    expect(screen.getAllByRole("radio", { name: "Any" })[0]).toBeChecked();
    expect(bridge("Size in mm")).toHaveValue("18");
  });

  it("ignores a previous group that no longer has frames", async () => {
    navigation.query = "gender=kids&lens=40&bridge=15";
    render(<SearchForm />);
    for (const radio of await screen.findAllByRole("radio")) expect(radio).not.toBeChecked();
  });

  it("can try again after a failed download", async () => {
    delete site.served["manifest.json"];
    render(<SearchForm />);
    expect(await screen.findByRole("alert")).toHaveTextContent("could not be loaded");
    site.served["manifest.json"] = manifest;
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("radio", { name: "Men" })).toBeInTheDocument();
  });
});
