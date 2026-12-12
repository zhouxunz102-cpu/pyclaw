import {
  Artwork,
  Shelf,
  Overview,
  review,
  labels as metrics,
} from "./portfolio";
import { useState, useEffect, useRef } from "react";
import { EditorContent, useEditor } from "@tiptap/react";
import { CreatorPanel } from "./creator";
import StarterKit from "@tiptap/starter-kit";
import Image from "@tiptap/extension-image";
import {
  Plus,
  ImagePlus,
  ArrowUpRight,
  FileText,
  Heart,
  Eye,
  Clock,
  ChevronRight,
  ArrowLeft,
  ChartSpline,
  RefreshCw,
  Bookmark,
  MessageCircle,
  Share2,
} from "lucide-react";
import {
  AreaChart,
  Area,
  ResponsiveContainer,
  XAxis,
  YAxis,
  Tooltip,
  CartesianGrid,
} from "recharts";
import {
  api,
  fields,
  toast,
  creative,
  works,
  image,
  when,
  platforms,
} from "./api";
// 展示可选平台，保留各平台独立备稿能力。
function Targets({ selected = ["xiaohongshu"] }) {
  return (
    <div className="row wrap">
      {Object.entries(platforms).map(([id, name]) => (
        <label key={id}>
          <input
            name="platforms"
            type="checkbox"
            value={id}
            defaultChecked={selected.includes(id)}
          />
          {name}
        </label>
      ))}
    </div>
  );
}
// 将编辑器内容转为旧版素材结构，按 Unicode 码点记录图片位置。
function serialize(doc, files) {
  let body = "",
    inline_images = [];
  doc.content?.forEach((p, i) => {
    if (i) body += "\n";
    p.content?.forEach((c) => {
      if (c.type === "image") {
        const path = c.attrs.alt;
        if (!files.includes(path)) files.push(path);
        inline_images.push({
          offset: [...body].length,
          file: files.indexOf(path),
        });
      } else body += c.text || "\n";
    });
  });
  return { body, inline_images, files };
}
// 以段落、图片节点恢复历史素材，避免执行粘贴的 HTML。
async function restore(row) {
  const text = [...row.body],
    content: any[] = [{ type: "paragraph", content: [] }];
  let last = 0;
  // 按换行符还原编辑器中的段落。
  const append = (s: string) =>
    s.split("\n").forEach((line, i) => {
      if (i) content.push({ type: "paragraph", content: [] });
      if (line) content.at(-1).content.push({ type: "text", text: line });
    });
  for (const pos of row.inline_images) {
    append(text.slice(last, pos.offset).join(""));
    last = pos.offset;
    const path = row.files[pos.file];
    const src = await api("preview", path).catch(() => {
      toast("部分历史图片无法预览，文件引用已保留");
      return "";
    });
    content.at(-1).content.push({ type: "image", attrs: { src, alt: path } });
  }
  append(text.slice(last).join(""));
  return { type: "doc", content };
}
// 素材列表、筛选、图文编辑和跨素材组合。
export function Materials({ go, setDraft, setPics, setZoom }) {
  const [items, setItems] = useState([]),
    [row, setRow] = useState<any>({ kind: "material" }),
    [q, setQ] = useState(""),
    [kind, setKind] = useState(""),
    [ids, setIds] = useState<string[]>([]),
    [prepare, setPrepare] = useState(false),
    [dirty, setDirty] = useState(false),
    [upload, setUpload] = useState(false);
  const seq = useRef(0);
  // 上传图片并按光标位置插入正文。
  const insert = async (files, pos?) => {
    setUpload(true);
    try {
      for (const file of Array.from(files) as File[]) {
        if (!file.type.startsWith("image/")) throw Error("请添加图片");
        const src = await image(file),
          alt = await api("upload", src);
        editor.chain().focus(pos).setImage({ src, alt }).run();
        pos = undefined;
      }
    } finally {
      setUpload(false);
    }
  };
  const editor = useEditor({
    extensions: [
      StarterKit.configure({
        heading: false,
        bulletList: false,
        orderedList: false,
        blockquote: false,
        codeBlock: false,
        horizontalRule: false,
        link: false,
        bold: false,
        italic: false,
        strike: false,
        code: false,
        underline: false,
      }),
      Image.configure({ inline: true, allowBase64: true }),
    ],
    onUpdate: () => setDirty(true),
    editorProps: {
      handleDrop(view, e, m, moved) {
        if (moved) return false;
        if (e.dataTransfer.files.length) {
          e.preventDefault();
          insert(
            e.dataTransfer.files,
            view.posAtCoords({ left: e.clientX, top: e.clientY })?.pos,
          );
          return true;
        }
        return false;
      },
      handlePaste(view, e) {
        e.preventDefault();
        if (e.clipboardData.files.length) insert(e.clipboardData.files);
        else
          view.dispatch(
            view.state.tr.insertText(e.clipboardData.getData("text/plain")),
          );
        return true;
      },
    },
  });
  // 刷新素材与想法列表。
  const refresh = async () => {
    const list = (await api(creative + "?limit=200")).items;
    setItems(list);
    return list;
  };
  // 恢复选中素材及其图文顺序。
  const open = async (r: any = { kind: kind || "material" }) => {
    if (upload || (dirty && !confirm("放弃未保存的编辑？"))) return;
    const n = ++seq.current;
    const doc = r.item_id ? await restore(r) : "";
    if (n !== seq.current) return;
    editor.commands.setContent(doc, { emitUpdate: false });
    setRow(r);
    setDirty(false);
  };
  useEffect(() => {
    if (editor)
      refresh().then((list) => {
        if (list.length && !seq.current && !editor.getText()) open(list[0]);
      });
  }, [editor]);
  // 记录未保存的素材字段。
  const change = (key, v) => {
    setDirty(true);
    setRow({ ...row, [key]: v });
  };
  // 校验当前表单并保存到对应的网关接口。
  const save = async () => {
    const extra = (row.files || []).filter(
      (_, i) => !row.inline_images.some((p) => p.file === i),
    );
    const data = serialize(editor.getJSON(), extra);
    const r = await api(creative, {
      ...row,
      ...data,
      tags:
        typeof row.tags === "string"
          ? row.tags.split(/[,，\s]+/).filter(Boolean)
          : row.tags || [],
      links:
        typeof row.links === "string"
          ? row.links.split("\n").filter(Boolean)
          : row.links || [],
    });
    setRow(r);
    setDirty(false);
    await refresh();
    toast("素材已保存");
    return r;
  };
  // 返回用于组合或备稿的素材编号。
  const selected = async () => {
    const r = dirty ? await save() : row;
    const keys = ids.length ? ids : [r.item_id].filter(Boolean);
    if (!keys.length) throw Error("请先选择素材");
    return keys;
  };
  return (
    <div className="split">
      <div className="list stack">
        <button className="primary" onClick={() => open()}>
          <Plus />
          新建素材
        </button>
        <input
          placeholder="搜索标题、分类或标签"
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
        <div className="tabs">
          {[
            ["", "全部"],
            ["material", "素材"],
            ["idea", "想法"],
          ].map(([id, n]) => (
            <button
              key={id}
              className={kind === id ? "active" : ""}
              onClick={() => setKind(id)}
            >
              {n}
            </button>
          ))}
        </div>
        <div className="scroll">
          {items
            .filter(
              (r) =>
                (!kind || r.kind === kind) &&
                [r.title, r.category, ...r.tags, r.body].join(" ").includes(q),
            )
            .map((r) => (
              <div
                key={r.item_id}
                className={
                  "pick " + (row.item_id === r.item_id ? "chosen" : "")
                }
                onClick={() => open(r)}
              >
                <div className="row">
                  <input
                    type="checkbox"
                    onClick={(e) => e.stopPropagation()}
                    checked={ids.includes(r.item_id)}
                    onChange={(e) =>
                      setIds(
                        e.target.checked
                          ? [...ids, r.item_id]
                          : ids.filter((i) => i !== r.item_id),
                      )
                    }
                  />
                  <b>{r.title || "无标题"}</b>
                </div>
                <small>
                  {r.category || r.kind_label}　{when(r.updated_ts)}
                </small>
              </div>
            ))}
        </div>
      </div>
      <div className="editor stack" data-dirty={dirty || upload}>
        <div className="row">
          <select
            value={row.kind}
            onChange={(e) => change("kind", e.target.value)}
          >
            <option value="material">素材</option>
            <option value="idea">想法</option>
          </select>
          <small>
            {upload
              ? "图片处理中…"
              : dirty
                ? "未保存"
                : row.item_id
                  ? "已保存"
                  : "新建"}
          </small>
          <div className="spacer" />
          <label className="btn">
            <ImagePlus />
            插入图片
            <input
              hidden
              type="file"
              multiple
              accept="image/*"
              onChange={(e) => {
                insert(e.target.files);
                e.target.value = "";
              }}
            />
          </label>
          <button disabled={upload} className="primary" onClick={save}>
            保存
          </button>
        </div>
        <div className="scroll stack">
          <input
            className="title"
            placeholder="无标题"
            value={row.title || ""}
            onChange={(e) => change("title", e.target.value)}
          />
          <div className="row">
            <input
              placeholder="分类"
              value={row.category || ""}
              onChange={(e) => change("category", e.target.value)}
            />
            <input
              placeholder="标签，用逗号分隔"
              value={
                Array.isArray(row.tags) ? row.tags.join(", ") : row.tags || ""
              }
              onChange={(e) => change("tags", e.target.value)}
            />
          </div>
          <small>拖放或粘贴图片到段落中，双击图片放大</small>
          <div
            onDoubleClickCapture={(e) => {
              if (
                e.target instanceof HTMLImageElement &&
                e.target.hasAttribute("src")
              ) {
                e.preventDefault();
                setZoom(e.target.src);
              }
            }}
          >
            <EditorContent editor={editor} />
          </div>
          {row.files?.map(
            (p, i) =>
              !row.inline_images.some((x) => x.file === i) && (
                <button
                  key={p}
                  onClick={async () => setZoom(await api("preview", p))}
                >
                  {p.split(/[\\/]/).pop()}
                </button>
              ),
          )}
          <textarea
            placeholder="来源链接，每行一个"
            value={
              Array.isArray(row.links) ? row.links.join("\n") : row.links || ""
            }
            onChange={(e) => change("links", e.target.value)}
          />
        </div>
        <div className="row">
          {row.item_id && (
            <button
              onClick={async () => {
                if (confirm("归档当前素材？")) {
                  await api(creative + "/" + row.item_id + "/archive", {});
                  setIds([]);
                  await refresh();
                  open();
                }
              }}
            >
              归档
            </button>
          )}
          <div className="spacer" />
          {ids.length > 0 && <small>已选 {ids.length} 项</small>}
          <button
            disabled={upload}
            onClick={async () => {
              const b = await api(creative + "/compose", {
                item_ids: await selected(),
              });
              setDraft((d) =>
                [d, b.body_with_images || b.body_draft, ...(b.links || [])]
                  .filter(Boolean)
                  .join("\n"),
              );
              const images = await Promise.all(
                (b.media_paths || [])
                  .slice(0, 4)
                  .map((p) => api("preview", p).catch(() => null)),
              );
              setPics((old) => [...old, ...images.filter(Boolean)].slice(0, 4));
              go("chat");
            }}
          >
            添加到对话
          </button>
          <button
            className="primary"
            disabled={upload}
            onClick={() => setPrepare(!prepare)}
          >
            生成备稿 <ArrowUpRight />
          </button>
        </div>
        {prepare && (
          <form
            className="card stack"
            onSubmit={async (e) => {
              e.preventDefault();
              const targets = new FormData(e.currentTarget).getAll("platforms");
              if (!targets.length) return toast("请选择平台");
              await api(creative + "/prepare", {
                item_ids: await selected(),
                platforms: targets,
                adapt_from_personas: true,
              });
              go("works");
            }}
          >
            <Targets />
            <button className="primary">确认生成</button>
          </form>
        )}
      </div>
    </div>
  );
}
// 合并本地作品和当前授权账号的统计，不改写原始备稿。
export function Works(p) {
  const { go, setWork } = p;
  const [items, setItems] = useState<any[]>([]),
    [row, setRow] = useState<any>(),
    [cards, setCards] = useState([]);
  // 使用作品编号关联发布时间、封面及最新计数。
  const load = async () => {
    const [d, b] = await Promise.all([
      api(works + "?limit=200"),
      api("xhs.status"),
    ]);
    const notes = new Map<string, any>(b.notes.map((n) => [n.work_id, n]));
    setItems(
      d.works.map((r) => {
        const n = notes.get(r.work_id);
        return {
          ...r,
          id: n?.id,
          date: n?.date,
          stamp: n?.published || r.created_ts,
          metrics: n?.metrics || r.metrics?.xiaohongshu,
        };
      }),
    );
  };
  useEffect(() => {
    load();
  }, []);
  // 防止迟到的详情覆盖新选择。
  const seq = useRef(0);
  const open = async (r) => {
    const token = ++seq.current;
    const full = await api(works + "/" + r.work_id);
    if (token === seq.current)
      setRow({ ...full, id: r.id, date: r.date, metrics: r.metrics });
  };
  return (
    <div className="page stack portfolio">
      <Shelf items={items} open={open} go={go} setWork={setWork} />
      {row && (
        <div className="shade">
          <div
            role="dialog"
            aria-label="作品详情"
            className="drawer stack detailPane"
          >
            <div className="row">
              <button
                onClick={() => {
                  if (
                    !document.querySelector('[data-dirty="true"]') ||
                    confirm("放弃未保存的修改？")
                  ) {
                    setRow(null);
                    setCards([]);
                  }
                }}
              >
                <ArrowLeft />
                返回作品
              </button>
              <div className="spacer" />
              <small>{row.status_label}</small>
            </div>
            <div className="row">
              <Artwork r={row} zoom={p.setZoom} />
              <div className="stack">
                <h3>{row.title}</h3>
                <small>
                  {row.date || "本地备稿"}　{row.account}
                </small>
                <div className="row wrap">
                  <button
                    onClick={() =>
                      review(
                        p,
                        [row],
                        "复盘这篇作品，分析标题、互动和改进方向。缺少正文时只分析已有信息。",
                      )
                    }
                  >
                    AI 复盘
                  </button>
                  <button
                    onClick={() =>
                      review(
                        p,
                        [row],
                        "从这篇作品延伸三个选题，并为首选方向生成一篇新的文稿。",
                      )
                    }
                  >
                    二次创作
                  </button>
                </div>
              </div>
            </div>
            {row.metrics && (
              <div className="miniStats">
                {Object.keys(metrics).map((k) => (
                  <div key={k}>
                    <small>{metrics[k]}</small>
                    <strong>{row.metrics[k] ?? "—"}</strong>
                  </div>
                ))}
              </div>
            )}
            <form
              className="card stack"
              onChange={(e) => (e.currentTarget.dataset.dirty = "true")}
              onSubmit={async (e) => {
                const form = e.currentTarget;
                const data = fields(e);
                data.platforms = new FormData(e.currentTarget).getAll(
                  "platforms",
                );
                const result = await api(
                  works + "/" + row.work_id + "/prepare",
                  data,
                );
                form.dataset.dirty = "false";
                setCards(result.cards || []);
                await load();
                await open(row);
                toast("备稿已更新");
              }}
            >
              <input className="title" name="title" defaultValue={row.title} />
              <textarea
                rows={5}
                name="body"
                placeholder="尚无本地正文，可在此补充备稿"
                defaultValue={row.body}
              />
              <Targets selected={row.platforms} />
              <button className="primary">保存并生成发布确认卡</button>
            </form>
            {cards.length > 0 && (
              <small>
                已准备 {cards.length} 张确认卡，请核对文稿后打开发布页。
              </small>
            )}
            {row.platforms.map((p) => (
              <div className="card" key={p}>
                <div className="row wrap">
                  <b>{platforms[p]}</b>
                  <small>{row.platform_status_labels[p]}</small>
                  <div className="spacer" />
                  <button
                    onClick={() =>
                      navigator.clipboard.writeText(
                        [
                          row.platform_overrides?.[p]?.title || row.title,
                          row.platform_overrides?.[p]?.body || row.body,
                        ].join("\n"),
                      )
                    }
                  >
                    复制文稿
                  </button>
                  <button
                    onClick={async () => {
                      await api("/api/publish/open", {
                        platform: p,
                        work_id: row.work_id,
                      });
                      await open(row);
                      await load();
                    }}
                  >
                    打开发布页
                  </button>
                  <button
                    onClick={async () => {
                      if (p === "xiaohongshu") {
                        setWork(row.work_id);
                        go("trends");
                      } else if (confirm("确认已在该平台发布？")) {
                        await api(
                          works + "/" + row.work_id,
                          { platform: p, platform_status: "user_done" },
                          "PATCH",
                        );
                        await load();
                        await open(row);
                      }
                    }}
                  >
                    {p === "xiaohongshu" ? "登记与趋势" : "标记已发布"}
                  </button>
                </div>
                <p>{row.platform_overrides?.[p]?.body || row.body_preview}</p>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
// 读取真实统计快照与采集计划，不用零代替缺失数据。
export function Trends(p) {
  const { work, setWork, go } = p;
  const [overview, overviewMode] = useState(!work);
  // 切换笔记后同时重置导入表单。
  const selectNote = (id) => {
    setWork(id);
    setEdit(false);
    overviewMode(false);
    document.querySelector(".portfolio")?.scrollIntoView();
  };
  const [browser, setBrowser] = useState<any>({ notes: [] });
  const automatic =
    browser.interval_min > 0 && browser.notes.some((n) => n.work_id === work);
  const [items, setItems] = useState([]),
    [data, setData] = useState<any>({}),
    [metric, setMetric] = useState("views"),
    [edit, setEdit] = useState(false);
  const path = works + "/" + work;
  // 刷新本页所需的网关数据。
  const load = () => api(path + "/note-tracking").then(setData);
  useEffect(() => {
    api(works + "?limit=200").then((d) => {
      const list = d.works.filter((w) => w.platforms.includes("xiaohongshu"));
      setItems(list);
      setWork((current) =>
        list.some((w) => w.work_id === current)
          ? current
          : list[0]?.work_id || "",
      );
    });
  }, [browser]);
  useEffect(() => {
    let alive = true;
    setData({});
    if (work)
      api(path + "/note-tracking").then((d) => {
        if (alive) setData(d);
      });
    return () => {
      alive = false;
    };
  }, [work, browser]);
  const rows = data.snapshots || [],
    last = rows.at(-1);
  return (
    <div className="page stack portfolio">
      <div className="row wrap">
        <div className="tabs">
          <button
            className={overview ? "active" : ""}
            onClick={() => overviewMode(true)}
          >
            数据概览
          </button>
          <button
            className={!overview ? "active" : ""}
            onClick={() => overviewMode(false)}
          >
            单篇分析
          </button>
        </div>
        <div className="spacer" />
        <small>
          {browser.account}
          {" · "}
          {browser.last_sync ? when(browser.last_sync) + " 更新" : ""}
        </small>
      </div>
      <div
        className="heading"
        hidden={overview}
        style={overview ? { display: "none" } : {}}
      >
        <div>
          <h2>笔记表现</h2>
          <small>
            小红书 · {last ? "最近更新 " + when(last.ts) : "暂无快照"}
          </small>
        </div>
        <div className="row">
          <select
            value={work}
            onChange={(e) => {
              setWork(e.target.value);
              setEdit(false);
            }}
          >
            {items.map((i) => (
              <option key={i.work_id} value={i.work_id}>
                {i.title}
              </option>
            ))}
          </select>
          <button disabled={!work} onClick={load}>
            <RefreshCw />
          </button>
          <button
            disabled={!work}
            className="primary"
            onClick={() => setEdit(!edit)}
          >
            {data.publication ? "导入数据" : "登记笔记"}
          </button>
        </div>
      </div>
      <details open={!overview || !browser.account}>
        <summary style={{ cursor: "pointer", color: "#48675c", fontSize: 13 }}>
          小红书 · {browser.notes.length} 篇笔记　同步与账号管理
        </summary>
        <CreatorPanel onChange={setBrowser} onView={selectNote} />
      </details>
      {overview ? (
        <Overview browser={browser} open={selectNote} p={p} />
      ) : (
        <>
          {!work && (
            <button onClick={() => go("works")}>
              请先准备一篇小红书作品 <ArrowUpRight />
            </button>
          )}
          {edit && (
            <form
              className="card stack"
              onSubmit={async (e) => {
                const v = fields(e);
                if (data.publication) {
                  const snapshots = v.rows
                    .trim()
                    .split("\n")
                    .map((line) => {
                      const values = line.split(",").map((x) => x.trim());
                      if (
                        values.length !== 6 ||
                        !values[0] ||
                        !values.slice(1).every((x) => /^\d+$/.test(x))
                      )
                        throw Error("每行需要时间及五项非负整数，请勿留空");
                      const [at, views, likes, comments, shares, collects] =
                        values;
                      return {
                        at: new Date(at).toISOString(),
                        views: +views,
                        likes: +likes,
                        comments: +comments,
                        shares: +shares,
                        collects: +collects,
                      };
                    });
                  await api(path + "/note-snapshots", { snapshots });
                } else
                  await api(path + "/note-tracking", {
                    ...v,
                    published_at: new Date(v.published_at).toISOString(),
                    hours: v.hours.split(",").map(Number),
                  });
                setEdit(false);
                load();
              }}
            >
              {data.publication ? (
                <textarea
                  required
                  name="rows"
                  placeholder="每行填写 时间,阅读,点赞,评论,分享,收藏"
                />
              ) : (
                <>
                  <input
                    required
                    type="url"
                    name="post_url"
                    placeholder="小红书笔记完整链接"
                  />
                  <label>
                    发布时间{" "}
                    <input required name="published_at" type="datetime-local" />
                  </label>
                  <label>
                    发布后采集时间（小时）{" "}
                    <input
                      required
                      name="hours"
                      defaultValue="1,3,6,12,24,72,168"
                    />
                  </label>
                </>
              )}
              <button className="primary">保存</button>
            </form>
          )}
          <div className="stats">
            {Object.keys(metrics).map((m, i) => {
              const Icon = [Eye, Heart, Bookmark, MessageCircle, Share2][i];
              return (
                <button
                  key={m}
                  className={"card " + (metric === m ? "chosen" : "")}
                  onClick={() => setMetric(m)}
                >
                  <small>
                    <Icon /> {metrics[m]}
                  </small>
                  <strong>{last?.[m]?.toLocaleString() ?? "—"}</strong>
                </button>
              );
            })}
          </div>
          <div className="card stack">
            <div className="row wrap">
              <h3>{metrics[metric]}趋势</h3>
              <div className="spacer" />
              <button
                disabled={!last}
                onClick={() =>
                  review(
                    p,
                    [
                      {
                        title: items.find((i) => i.work_id === work)?.title,
                        metrics: last,
                        asOf: when(last.ts),
                        change:
                          rows.length > 1
                            ? Object.fromEntries(
                                Object.keys(metrics).map((k) => [
                                  k,
                                  rows[0][k] != null && last[k] != null
                                    ? last[k] - rows[0][k]
                                    : null,
                                ]),
                              )
                            : undefined,
                      },
                    ],
                    "根据这篇作品首次至最新采样的变化，给出复盘和具体改进建议。",
                  )
                }
              >
                AI 复盘
              </button>
            </div>
            {rows.length ? (
              <ResponsiveContainer width="100%" height={255}>
                <AreaChart data={rows} margin={{ right: 20, top: 10 }}>
                  <defs>
                    <linearGradient id="fill" x1="0" y1="0" x2="0" y2="1">
                      <stop
                        offset="0%"
                        stopColor="#4aa88e"
                        stopOpacity={0.24}
                      />
                      <stop offset="100%" stopColor="#4aa88e" stopOpacity={0} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid vertical={false} stroke="#eff1f1" />
                  <XAxis
                    type="number"
                    domain={["dataMin", "dataMax"]}
                    ticks={rows.map((r) => r.ts)}
                    dataKey="ts"
                    tickFormatter={when}
                    minTickGap={32}
                  />
                  <YAxis width={50} />
                  <Tooltip labelFormatter={when} />
                  <Area
                    type="monotone"
                    name={metrics[metric]}
                    dataKey={metric}
                    stroke="#23866c"
                    strokeWidth={2.5}
                    fill="url(#fill)"
                    dot={{ r: 3 }}
                    isAnimationActive={false}
                  />
                </AreaChart>
              </ResponsiveContainer>
            ) : (
              <p>登记笔记并导入数据或连接采集器后显示趋势。</p>
            )}
          </div>
          <div className="card stack">
            <div className="row">
              <h3>采集计划</h3>
              <div className="spacer" />
              <button onClick={() => go("settings")}>
                {data.collector_configured
                  ? "已配置本机采集器"
                  : automatic
                    ? "浏览器定时同步"
                    : "未配置采集器"}{" "}
                <ChevronRight />
              </button>
            </div>
            {data.jobs?.map((j) => (
              <div className="line" key={j.due_at}>
                <Clock />
                {when(j.due_at)}
                <div className="spacer" />
                {j.error ||
                  (j.collected_at
                    ? "已采集 " + when(j.collected_at)
                    : data.collector_configured || automatic
                      ? "等待采集"
                      : "等待配置")}
              </div>
            ))}
          </div>
        </>
      )}
    </div>
  );
}
