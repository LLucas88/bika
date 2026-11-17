"use client";
import {
  createContext,
  useContext,
  useId,
  useState,
  type ReactNode,
} from "react";

const NavigationContext = createContext<{
  selected: string | null;
  expanded: string | null | undefined;
  activate: (label: string) => void;
  toggle: (label: string) => void;
} | null>(null);

export function SidebarNavigation({ children }: { children: ReactNode }) {
  const [selected, setSelected] = useState<string | null>(null);
  const [expanded, setExpanded] = useState<string | null | undefined>(
    undefined,
  );
  return (
    <NavigationContext.Provider
      value={{
        selected,
        expanded,
        activate: (label) => {
          setSelected(label);
          setExpanded(label);
        },
        toggle: (label) => {
          setSelected(label);
          setExpanded(expanded === label ? null : label);
        },
      }}
    >
      <nav aria-label="BI 导航">{children}</nav>
    </NavigationContext.Provider>
  );
}

export function NavGroup({
  label,
  children,
  nested = false,
  selected = false,
  onSelect,
}: {
  label: string;
  children: ReactNode;
  nested?: boolean;
  selected?: boolean;
  onSelect?: () => void;
}) {
  const [open, setOpen] = useState(true);
  const navigation = useContext(NavigationContext);
  const root = !nested && navigation;
  const expanded = root
    ? navigation.expanded === undefined || navigation.expanded === label
    : open;
  const id = useId();
  return (
    <div className={nested ? "bk-nav-group bk-nav-nested" : "bk-nav-group"}>
      <button
        className="bk-nav-toggle"
        aria-expanded={expanded}
        data-selected={
          root && navigation.selected === label ? "true" : undefined
        }
        aria-controls={id}
        aria-current={nested && selected ? "page" : undefined}
        onClick={() => {
          if (root) navigation.toggle(label);
          else setOpen(!open);
          onSelect?.();
        }}
      >
        {label}
      </button>
      <div
        id={id}
        hidden={!expanded}
        onClick={root ? () => navigation.activate(label) : undefined}
      >
        {children}
      </div>
    </div>
  );
}
