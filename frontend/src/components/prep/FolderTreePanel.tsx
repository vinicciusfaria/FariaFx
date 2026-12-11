import { useState } from "react";
import {
  ChevronDown,
  ChevronRight,
  Clock,
  Folder,
  FolderOpen,
  HardDrive,
  Library,
  ListMusic,
  Sparkles,
} from "lucide-react";
import type { FolderTreeNode } from "../../types/faria";

interface FolderTreePanelProps {
  tree: FolderTreeNode[];
  selectedNodeId: string;
  onSelectNode: (node: FolderTreeNode) => void;
}

function NodeIcon({ node, expanded }: { node: FolderTreeNode; expanded: boolean }) {
  const size = 13;
  const sw = 1.75;
  if (node.kind === "drive") return <HardDrive size={size} strokeWidth={sw} />;
  if (node.kind === "playlist") return <ListMusic size={size} strokeWidth={sw} />;
  if (node.kind === "history") return <Clock size={size} strokeWidth={sw} />;
  if (node.kind === "smart") {
    return node.id === "with_cues" ? (
      <Sparkles size={size} strokeWidth={sw} />
    ) : (
      <Library size={size} strokeWidth={sw} />
    );
  }
  return expanded ? (
    <FolderOpen size={size} strokeWidth={sw} />
  ) : (
    <Folder size={size} strokeWidth={sw} />
  );
}

export function FolderTreePanel({ tree, selectedNodeId, onSelectNode }: FolderTreePanelProps) {
  const [expandedIds, setExpandedIds] = useState<Record<string, boolean>>({
    "group:drives": true,
    "group:playlist": true,
    "group:history": false,
  });

  const toggleExpand = (id: string) => {
    setExpandedIds((prev) => ({ ...prev, [id]: !prev[id] }));
  };

  const renderNode = (node: FolderTreeNode, depth: number) => {
    const hasChildren = node.children && node.children.length > 0;
    const isExpanded = Boolean(expandedIds[node.id]);
    const isSelected = node.id === selectedNodeId;
    const isGroupHeader = node.kind === "group";

    const activate = () => {
      if (isGroupHeader) {
        toggleExpand(node.id);
      } else {
        onSelectNode(node);
      }
    };

    return (
      <div key={node.id}>
        <div
          role="button"
          tabIndex={0}
          className={`tree-row ${isSelected ? "selected" : ""} ${isGroupHeader ? "group-row" : ""}`}
          style={{ paddingLeft: 6 + depth * 14 }}
          onClick={activate}
          onKeyDown={(e) => {
            if (e.key === "Enter" || e.key === " ") {
              e.preventDefault();
              activate();
            }
          }}
        >
          <span
            style={{ width: 14, display: "inline-flex", justifyContent: "center", flexShrink: 0 }}
            onClick={(e) => {
              if (hasChildren) {
                e.stopPropagation();
                toggleExpand(node.id);
              }
            }}
          >
            {hasChildren ? (
              isExpanded ? (
                <ChevronDown size={12} strokeWidth={1.9} />
              ) : (
                <ChevronRight size={12} strokeWidth={1.9} />
              )
            ) : null}
          </span>

          <NodeIcon node={node} expanded={isExpanded} />
          <span className="tree-label" title={node.label}>
            {node.label}
          </span>
          <span className="tree-count mono">{node.count.toLocaleString("pt-BR")}</span>
        </div>

        {hasChildren && isExpanded && node.children.map((child) => renderNode(child, depth + 1))}
      </div>
    );
  };

  return (
    <aside className="pane" aria-label="Navegação de pastas e playlists">
      <div className="pane-header">
        <div className="pane-title">
          <Folder size={12} strokeWidth={1.85} />
          <span>Navegar Pastas</span>
        </div>
      </div>
      <div className="tree-scroll">{tree.map((node) => renderNode(node, 0))}</div>
    </aside>
  );
}
