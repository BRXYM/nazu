export type ActionDefinition = {
  id: string;
  title: string;
  category: string;
  keywords?: string[];
  enabled?: boolean;
  run: () => void | Promise<unknown>;
};
