import { iconSvg } from "../icons";

export function Icon({ name, size = 14 }: { name: string; size?: number }) {
  return <span className="icon" dangerouslySetInnerHTML={{ __html: iconSvg(name, size) }} />;
}
