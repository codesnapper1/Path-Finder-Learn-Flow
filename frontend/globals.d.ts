interface PathFinderGraphInstance {
  destroy(): void;
  zoom(factor: number): void;
  fit(): void;
  layout(force?: boolean): void;
}

declare class PathFinderGraph {
  constructor(
    stage: Element,
    data: unknown,
    onSelect?: (node: {
      id: string;
      label: string;
      description: string;
      state: string;
      unlock_count: number;
    }) => void
  );
  destroy(): void;
  zoom(factor: number): void;
  fit(): void;
  layout(force?: boolean): void;
}

interface Window { PathFinderGraph: typeof PathFinderGraph; }
