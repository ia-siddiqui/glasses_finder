import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { FrameCard } from "@/components/FrameCard";
import { PAGE_SIZE } from "@/components/ResultsList";
import { ResultsView } from "@/components/ResultsView";
import { clearCatalogue } from "@/lib/catalogue";
import type { CatalogueFrame } from "@/lib/generated-types";

import { fakeCatalogue } from "../fakeFetch";
import { files, frame } from "../sample";

const navigation = vi.hoisted(() => ({ query: "", replace: vi.fn() }));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: navigation.replace }),
  useSearchParams: () => new URLSearchParams(navigation.query),
}));

let site: ReturnType<typeof fakeCatalogue>;
const user = userEvent.setup();

beforeEach(() => {
  clearCatalogue();
  site = fakeCatalogue();
  navigation.replace.mockReset();
});

function open(query: string) {
  navigation.query = query;
  return render(<ResultsView />);
}

const names = () =>
  screen.getAllByRole("heading", { level: 2 }).map((heading) => heading.textContent);

describe("ResultsView", () => {
  it("shows matches in order, with a way back to the search", async () => {
    open("gender=women&lens=48-58&bridge=16-20");
    expect(screen.getByRole("status")).toHaveTextContent("Finding glasses…");
    expect(await screen.findByText("4 matches")).toBeInTheDocument();
    // The middle of the range is a 53 mm lens and an 18 mm bridge.
    expect(names()).toEqual(["Acme Near", "Acme Middle", "Acme Narrow", "Acme Wide"]);
    expect(screen.getByText("Women, lens 48-58 mm, bridge 16-20 mm")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Change search" })).toHaveAttribute(
      "href",
      "/?gender=women&lens=48-58&bridge=16-20",
    );
  });

  it("shows one match in the singular, with nothing to sort", async () => {
    open("gender=women&lens=52&bridge=18");
    expect(await screen.findByText("1 match")).toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: "Sort by" })).not.toBeInTheDocument();
  });

  it("sorts as the address says, and puts a new order in the address", async () => {
    const view = open("gender=women&lens=48-58&bridge=16-20&sort=price-high");
    await screen.findByText("4 matches");
    const sort = screen.getByRole("combobox", { name: "Sort by" });
    expect(sort).toHaveValue("price-high");

    await user.selectOptions(sort, "Name: A to Z");
    expect(navigation.replace).toHaveBeenCalledWith(
      "/results?gender=women&lens=48-58&bridge=16-20&sort=name",
      { scroll: false },
    );
    navigation.query = "gender=women&lens=48-58&bridge=16-20&sort=name";
    view.rerender(<ResultsView />);
    expect(names()).toEqual(["Acme Middle", "Acme Narrow", "Acme Near", "Acme Wide"]);

    await user.selectOptions(sort, "Best match");
    expect(navigation.replace).toHaveBeenLastCalledWith(
      "/results?gender=women&lens=48-58&bridge=16-20",
      { scroll: false },
    );
  });

  it("starts a new order from the first page", async () => {
    const view = open("gender=men&lens=56&bridge=19");
    await screen.findByText("60 matches");
    await user.click(screen.getByRole("button", { name: "Show more" }));
    expect(names()).toHaveLength(60);
    navigation.query = "gender=men&lens=56&bridge=19&sort=name";
    view.rerender(<ResultsView />);
    expect(names()).toHaveLength(PAGE_SIZE);
  });

  it("ignores an unknown sort", async () => {
    open("gender=women&lens=48-58&bridge=16-20&sort=cheapest");
    await screen.findByText("4 matches");
    expect(screen.getByRole("combobox", { name: "Sort by" })).toHaveValue("best");
  });

  it("updates when the address changes", async () => {
    const view = open("gender=women&lens=52&bridge=18");
    await screen.findByText("1 match");
    navigation.query = "gender=women&lens=58&bridge=20";
    view.rerender(<ResultsView />);
    expect(screen.queryByText("Acme Middle")).not.toBeInTheDocument();
    expect(await screen.findByText("Acme Wide")).toBeInTheDocument();
  });

  it("shows long lists a page at a time", async () => {
    open("gender=men&lens=56&bridge=19");
    await screen.findByText("60 matches");
    expect(names()).toHaveLength(PAGE_SIZE);
    await user.click(screen.getByRole("button", { name: "Show more" }));
    expect(names()).toHaveLength(60);
    expect(screen.queryByRole("button", { name: "Show more" })).not.toBeInTheDocument();
  });

  it("suggests what to do when nothing matches", async () => {
    open("gender=women&lens=70&bridge=18");
    expect(await screen.findByText("0 matches")).toBeInTheDocument();
    expect(screen.getByText(/go from 48 to 58 mm for lenses/)).toBeInTheDocument();
  });

  it("handles a group without frames", async () => {
    open("gender=kids&lens=45&bridge=15");
    expect(await screen.findByText("0 matches")).toBeInTheDocument();
    expect(screen.queryByText(/mm for lenses/)).not.toBeInTheDocument();
  });

  it("searches by one size only", async () => {
    open("gender=women&bridge=18");
    expect(await screen.findByText("2 matches")).toBeInTheDocument();
    expect(screen.getByText("Women, lens any size, bridge 18 mm")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Change search" })).toHaveAttribute(
      "href",
      "/?gender=women&bridge=18",
    );
    expect(site.requests).toContain("women-2.222222222222.json");
  });

  it.each(["gender=women", "gender=women&lens=52&bridge=x"])("explains a broken link: %j", (query) => {
    open(query);
    expect(screen.getByText(/incomplete or has a mistake/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Start a search" })).toHaveAttribute("href", "/");
    expect(site.requests).toEqual([]);
  });

  it("can try again after a failed download", async () => {
    const name = "women-1.111111111111.json";
    delete site.served[name];
    open("gender=women&lens=52&bridge=18");
    await screen.findByRole("alert");
    site.served[name] = files[name];
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("1 match")).toBeInTheDocument();
  });
});

describe("FrameCard", () => {
  const show = (changes: Partial<CatalogueFrame> = {}) => {
    render(<FrameCard frame={frame(changes)} retailerName="Asda Opticians" />);
    return within(screen.getByRole("article"));
  };

  it("shows every detail and links to the retailer safely", () => {
    const card = show({ price_pence: 129950, colours: ["Black", "Gold"] });
    for (const text of ["52 mm", "18 mm", "140 mm", "£1,299.50", "Black, Gold", "In stock"]) {
      expect(card.getByText(text)).toBeInTheDocument();
    }
    const link = card.getByRole("link", {
      name: "View at Asda Opticians: Acme A1 (opens in a new tab)",
    });
    expect(link).toHaveAttribute("href", expect.stringMatching(/^https:/));
    expect(link).toHaveAttribute("rel", "noopener");
  });

  it.each([
    ["limited", "Limited stock"],
    ["in_store_only", "In store only"],
    ["unknown", "Check stock"],
  ] as const)("labels %s stock", (availability, label) => {
    expect(show({ availability }).getByText(label)).toBeInTheDocument();
  });

  it("leaves out unknown details", () => {
    const card = show({ arm_mm: null, colours: [] });
    expect(card.queryByText("Arm")).not.toBeInTheDocument();
  });

  it("shows the retailer's photo without sending which page it was on", () => {
    const card = show({ image_url: "https://images.example.com/a.jpg" });
    const photo = card.getByRole("presentation");
    expect(photo).toHaveAttribute("src", "https://images.example.com/a.jpg");
    expect(photo).toHaveAttribute("referrerpolicy", "no-referrer");
    expect(photo).toHaveAttribute("loading", "lazy");
  });

  it("hides a photo that fails to load", () => {
    const card = show({ image_url: "https://images.example.com/gone.jpg" });
    fireEvent.error(card.getByRole("presentation"));
    expect(card.queryByRole("presentation")).not.toBeInTheDocument();
    expect(card.getByRole("heading")).toBeInTheDocument();
  });

  it.each([null, undefined, "", "http://images.example.com/a.jpg", "javascript:alert(1)"])(
    "shows no photo for %j",
    (image_url) => {
      expect(show({ image_url }).queryByRole("presentation")).not.toBeInTheDocument();
    },
  );

  it.each([
    [{ name: "OX8191", brand: "Oakley" }, "Oakley OX8191"],
    [{ name: "OAKLEY OX8191", brand: "Oakley" }, "OAKLEY OX8191"],
    [{ name: "Arlo", brand: "Asda Opticians" }, "Arlo"],
    [{ name: "Arlo", brand: null }, "Arlo"],
  ])("names %j", (changes, expected) => {
    expect(show(changes).getByRole("heading")).toHaveTextContent(expected);
  });
});
